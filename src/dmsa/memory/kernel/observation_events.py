"""观测状态事件的只追加账本与按版本回看.

对应 ``AGENT_MEMORY_FRONTIER_PLAN_2026-12-12.md`` §2.1 的「同步排查观测状态」:
``observation_status`` 每条观测只留一行当前状态, 后续决定覆盖前一决定, 时间回看
随之失真（撤销后再恢复, 回看撤销前的版本会错误地看到原文）. 本模块把每次决定
各追加一行事件, 语义与 :mod:`dmsa.memory.adapters.fact_events` 一致:

- ``event_seq``: 同一观测键的决定追加顺序, 回看排序键;
- ``decided_revision``: 决定归属的写入版本, 回看过滤键;
- ``actor_kind``: ``system``（双向归位）/ ``explicit``（显式撤销/复活）
  / ``backfill``（旧库迁移回填）.

按版本回看: 取 ``decided_revision <= 指定版本`` 的最后一个事件决定有效性;
没有事件视为初始活跃. ``observation_status`` 当前行保留、只加速当前查询.
旧库被覆盖的区间没有原始事件, 标为历史未知, 不做猜测重建.
"""

from __future__ import annotations

import sqlite3
from typing import Any

from dmsa.memory.coding.schema_events import OBSERVATION_STATUS_EVENTS_SCHEMA

ACTOR_SYSTEM = "system"
ACTOR_EXPLICIT = "explicit"
ACTOR_BACKFILL = "backfill"

STATE_REVOKED = "revoked"

_MAX_REVISION = 2**63 - 1

# 观测键在事件表里的列序, 供同一键的多处 WHERE 复用.
_KEY_COLUMNS = ("user_id", "session_id", "mid", "quote", "metric", "cond_key")


def ensure_event_table(db: sqlite3.Connection) -> None:
    """确保观测事件表存在; 已存在时只读探测, 避免隐式 COMMIT 破坏外层事务."""
    if db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='observation_status_events'"
    ).fetchone():
        return
    db.executescript(OBSERVATION_STATUS_EVENTS_SCHEMA)


def append_event(
    db: sqlite3.Connection,
    scope: str,
    session: str,
    mid: str,
    quote: str,
    metric: str,
    key: str,
    state: str,
    revision: int,
    decided_by: str,
    actor_kind: str,
) -> int:
    """为一次观测状态决定追加一行事件, 返回本次决定的 event_seq."""
    row = db.execute(
        "SELECT COALESCE(MAX(event_seq), -1) FROM observation_status_events "
        "WHERE user_id=? AND session_id=? AND mid=? AND quote=? AND metric=? AND cond_key=?",
        (scope, session, mid, quote, metric, key),
    ).fetchone()
    seq = int(row[0]) + 1
    db.execute(
        "INSERT INTO observation_status_events VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        (scope, session, mid, quote, metric, key, seq, revision, state, decided_by, actor_kind),
    )
    return seq


def _key_params(scope: str, session: str, mid: str, quote: str, metric: str, key: str) -> tuple[
    str, str, str, str, str, str
]:
    """观测键的参数元组."""
    return (scope, session, mid, quote, metric, key)


def observation_state_at(
    db: sqlite3.Connection,
    scope: str,
    session: str,
    mid: str,
    quote: str,
    metric: str,
    key: str,
    revision: int | None,
) -> str:
    """返回观测在指定写入版本的有效状态; 没有不晚于该版本的事件时视为活跃."""
    effective = revision if revision is not None else _MAX_REVISION
    row = db.execute(
        "SELECT state FROM observation_status_events WHERE user_id=? AND session_id=? "
        "AND mid=? AND quote=? AND metric=? AND cond_key=? AND decided_revision<=? "
        "ORDER BY event_seq DESC LIMIT 1",
        (*_key_params(scope, session, mid, quote, metric, key), effective),
    ).fetchone()
    return str(row["state"]) if row else "active"


def revoked_keys_at(
    db: sqlite3.Connection, scope: str, sessions: list[str], revision: int | None
) -> set[tuple[str, str, str, str]]:
    """返回指定版本口径下已撤销观测的 (mid, 引文, metric, 条件键) 集合.

    语义: 存在一条不晚于指定版本的撤销事件, 且它是该版本前最后一个决定,
    才算撤销; 之后的新决定（如 re-promote）不改变过去的回看结果.
    """
    if not sessions:
        return set()
    effective = revision if revision is not None else _MAX_REVISION
    slots = ",".join("?" for _ in sessions)
    rows = db.execute(
        f"SELECT e.mid, e.quote, e.metric, e.cond_key FROM observation_status_events e "
        f"WHERE e.user_id=? AND e.session_id IN ({slots}) "
        f"AND e.decided_revision<=? AND e.state=? AND NOT EXISTS ("
        f"SELECT 1 FROM observation_status_events e2 "
        f"WHERE e2.user_id=e.user_id AND e2.session_id=e.session_id AND e2.mid=e.mid "
        f"AND e2.quote=e.quote AND e2.metric=e.metric AND e2.cond_key=e.cond_key "
        f"AND e2.decided_revision<=? AND e2.event_seq>e.event_seq)",
        (scope, *sessions, effective, STATE_REVOKED, effective),
    ).fetchall()
    return {(str(r["mid"]), str(r["quote"]), str(r["metric"]), str(r["cond_key"])) for r in rows}


def backfill_events_from_status(db: sqlite3.Connection) -> int:
    """把既有 observation_status 当前行回填为 backfill 事件, 返回回填行数（幂等）."""
    ensure_event_table(db)
    cursor = db.execute(
        "INSERT INTO observation_status_events("
        "user_id, session_id, mid, quote, metric, cond_key, event_seq, "
        "decided_revision, state, decided_by, actor_kind) "
        "SELECT s.user_id, s.session_id, s.mid, s.quote, s.metric, s.cond_key, 0, "
        "s.decided_revision, s.state, s.decided_by, ? "
        "FROM observation_status s WHERE NOT EXISTS ("
        "SELECT 1 FROM observation_status_events e "
        "WHERE e.user_id=s.user_id AND e.session_id=s.session_id "
        "AND e.mid=s.mid AND e.quote=s.quote AND e.metric=s.metric "
        "AND e.cond_key=s.cond_key)",
        (ACTOR_BACKFILL,),
    )
    return cursor.rowcount


def event_history(
    db: sqlite3.Connection, scope: str, session: str, metric: str, key: str
) -> list[dict[str, Any]]:
    """按追加顺序返回同键观测的全部状态事件, 供审计与历史未知区间定位."""
    ensure_event_table(db)
    rows = db.execute(
        "SELECT mid, quote, event_seq, decided_revision, state, decided_by, actor_kind "
        "FROM observation_status_events WHERE user_id=? AND session_id=? AND metric=? "
        "AND cond_key=? ORDER BY event_seq",
        (scope, session, metric, key),
    ).fetchall()
    return [dict(row) for row in rows]
