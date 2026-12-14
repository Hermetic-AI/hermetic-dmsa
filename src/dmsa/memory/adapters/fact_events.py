"""事实状态事件的只追加账本与按版本回看.

对应 ``AGENT_MEMORY_FRONTIER_PLAN_2026-12-12.md`` §2.1:「恢复一条记忆会改变过去的
查询结果」. 根因是 ``fact_status`` 每条事实只留一行当前状态, 后续决定覆盖前一决定,
历史查询只能看到最后一次决定. 本模块把每一次决定各追加一行事件:

- ``event_seq``: 同一事实决定的追加顺序, 单调递增, 是回看的排序键;
- ``decided_revision``: 决定归属的写入版本, 是回看的过滤键;
- ``actor_kind``: ``system``(自动归位/传播) / ``explicit``(显式撤销/复活/重算)
  / ``backfill``(旧库迁移回填, 仅证明「自该版本起状态如此」).

按版本回看的语义: 取 ``decided_revision <= 指定版本`` 的最后一个事件决定状态;
没有任何事件时视为初始活跃. ``fact_status`` 当前行保留, 只加速最新查询, 回看
不再读它. 旧库已被覆盖的区间没有原始事件, 标为历史未知, 不做猜测重建.

本模块不 import :mod:`dmsa.memory.adapters.fact_support`(后者依赖本模块追加事件),
状态字符串与该模块的 ``STATE_*`` 常量的对应关系由测试锁定.
"""

from __future__ import annotations

import sqlite3

from dmsa.memory.coding.schema_events import FACT_STATUS_EVENTS_SCHEMA

# 操作者类型: 谁做出的这个状态决定.
ACTOR_SYSTEM = "system"
ACTOR_EXPLICIT = "explicit"
ACTOR_BACKFILL = "backfill"

# 回看口径下的失效状态: 与 fact_support.STATE_REVOKED / STATE_STALE 对应,
# 一致性由 tests/test_fact_temporal_replay.py 锁定.
INACTIVE_STATES = ("revoked", "stale")

_MAX_REVISION = 2**63 - 1


def ensure_event_table(db: sqlite3.Connection) -> None:
    """确保事件表存在; 已存在时只读探测, 避免隐式 COMMIT 破坏外层事务."""
    if db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='fact_status_events'"
    ).fetchone():
        return
    db.executescript(FACT_STATUS_EVENTS_SCHEMA)


def append_event(
    db: sqlite3.Connection,
    scope: str,
    mid: str,
    body: str,
    state: str,
    revision: int,
    decided_by: str,
    actor_kind: str,
) -> int:
    """为一次状态决定追加一行事件, 返回本次决定的 event_seq.

    ``event_seq`` 取该事实现有最大序号加一; 写入路径持有存储锁, 无并发竞争.
    """
    row = db.execute(
        "SELECT COALESCE(MAX(event_seq), -1) FROM fact_status_events "
        "WHERE user_id=? AND mid=? AND body=?",
        (scope, mid, body),
    ).fetchone()
    seq = int(row[0]) + 1
    db.execute(
        "INSERT INTO fact_status_events VALUES(?,?,?,?,?,?,?,?)",
        (scope, mid, body, seq, revision, state, decided_by, actor_kind),
    )
    return seq


def fact_state_at(
    db: sqlite3.Connection, scope: str, mid: str, body: str, revision: int | None
) -> str:
    """返回事实在指定写入版本的有效状态; 没有不晚于该版本的事件时视为活跃."""
    effective = revision if revision is not None else _MAX_REVISION
    row = db.execute(
        "SELECT state FROM fact_status_events WHERE user_id=? AND mid=? AND body=? "
        "AND decided_revision<=? ORDER BY event_seq DESC LIMIT 1",
        (scope, mid, body, effective),
    ).fetchone()
    return str(row["state"]) if row else "active"


def active_filter_at(
    alias: str, revision: int | None, *, inactive_states: tuple[str, ...] = INACTIVE_STATES
) -> tuple[str, tuple[object, ...]]:
    """返回「该事实在指定版本仍活跃」的 SQL 片段与参数.

    语义: 存在一条不晚于指定版本的失效事件, 且它是该版本前最后一个决定,
    才把事实剔除; 之后的新决定(如 re-promote)不会改写历史回看.
    """
    effective = revision if revision is not None else _MAX_REVISION
    states = ",".join("?" for _ in inactive_states)
    clause = (
        f" AND NOT EXISTS (SELECT 1 FROM fact_status_events e "
        f"WHERE e.user_id={alias}.user_id AND e.mid={alias}.mid AND e.body={alias}.body "
        f"AND e.decided_revision<=? AND e.state IN ({states}) AND NOT EXISTS ("
        f"SELECT 1 FROM fact_status_events e2 WHERE e2.user_id=e.user_id "
        f"AND e2.mid=e.mid AND e2.body=e.body AND e2.decided_revision<=? "
        f"AND e2.event_seq>e.event_seq))"
    )
    params: tuple[object, ...] = (effective, *inactive_states, effective)
    return clause, params


def backfill_events_from_status(db: sqlite3.Connection) -> int:
    """把既有 fact_status 当前行回填为 backfill 事件, 返回回填行数.

    只对完全没有事件的事实补一条; 已有事件的事实不动. 旧库被覆盖的决定
    无法恢复, 对应区间按历史未知处理(回看该版本时事实视为仍活跃).
    """
    ensure_event_table(db)
    cursor = db.execute(
        "INSERT INTO fact_status_events("
        "user_id, mid, body, event_seq, decided_revision, state, decided_by, actor_kind) "
        "SELECT s.user_id, s.mid, s.body, 0, s.decided_revision, s.state, s.decided_by, ? "
        "FROM fact_status s WHERE NOT EXISTS ("
        "SELECT 1 FROM fact_status_events e WHERE e.user_id=s.user_id "
        "AND e.mid=s.mid AND e.body=s.body)",
        (ACTOR_BACKFILL,),
    )
    return cursor.rowcount


def event_history(
    db: sqlite3.Connection, scope: str, mid: str, body: str
) -> list[dict[str, object]]:
    """按追加顺序返回一条事实的全部状态事件, 供审计与历史未知区间定位."""
    ensure_event_table(db)
    rows = db.execute(
        "SELECT event_seq, decided_revision, state, decided_by, actor_kind "
        "FROM fact_status_events WHERE user_id=? AND mid=? AND body=? "
        "ORDER BY event_seq",
        (scope, mid, body),
    ).fetchall()
    return [dict(row) for row in rows]
