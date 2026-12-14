"""观测层的同键撤销与 re-promote: 判定相反的新观测撤销旧观测, 原文保留可审计.

参照 TEPA（2608.07429）与 :mod:`dmsa.memory.adapters.fact_supersede` 的事实层语义,
把同键有效性替换扩展到条件观测层:

- 键 = ``(session, metric, 条件集合)``; 冲突 = 同键判定（passed）相反;
- 新观测入库时双向归位: 撤销判定相反的旧观测, 若判定相反的更新观测已在场则撤销自己;
  同 revision 的并列矛盾保留出处, 不互相撤销;
- 撤销不删原文（原文在消息里）, 只写 ``observation_status`` 状态行,
  :func:`observation_history` 供审计, :func:`repromote_observation` 是纠错通道;
- 撤销决定带 revision, 只对其决定序号之后的查询生效, 时间旅行回看不受影响:
  每次决定同时追加到 ``observation_status_events`` 只追加事件表
  （见 :mod:`dmsa.memory.kernel.observation_events`）, 撤销后再恢复不会把
  撤销前版本的回看改写回来;
- 言语撤回（「撤回上一条报告」）仍由查询期的 ``_correct`` 处理, 不在此落库.
"""

from __future__ import annotations

import sqlite3
from typing import TYPE_CHECKING, Any

from dmsa.memory.coding.models import CodingMemoryValidationError
from dmsa.memory.coding.schema import OBSERVATION_STATUS_SCHEMA
from dmsa.memory.coding.temporal import AsOf
from dmsa.memory.kernel.observation_events import (
    ACTOR_EXPLICIT as ACTOR_EXPLICIT,
)
from dmsa.memory.kernel.observation_events import (
    ACTOR_SYSTEM,
    append_event,
    ensure_event_table,
    event_history,
    revoked_keys_at,
)

if TYPE_CHECKING:
    from dmsa.memory.kernel.observations import Observation

STATE_ACTIVE = "active"
STATE_REVOKED = "revoked"


def ensure_observation_status(db: sqlite3.Connection) -> None:
    """确保观测状态表与事件表存在; 旧库首次读写时补齐, 不覆盖既有状态."""
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='observation_status'").fetchone():
        ensure_event_table(db)
        return
    db.executescript(OBSERVATION_STATUS_SCHEMA)
    ensure_event_table(db)


def cond_key(conditions: tuple[tuple[str, str], ...]) -> str:
    """把条件集合折成稳定字符串键."""
    return ",".join(f"{k}={v}" for k, v in conditions)


def _commit_if_standalone(db: sqlite3.Connection, outer: bool) -> None:
    """独立调用时收尾提交, 不干扰调用方已开启的事务."""
    if not outer and db.in_transaction:
        db.commit()


def _set_state(
    db: sqlite3.Connection,
    scope: str,
    session: str,
    mid: str,
    quote: str,
    metric: str,
    key: str,
    state: str,
    decided_revision: int,
    decided_by: str,
    *,
    actor_kind: str = ACTOR_SYSTEM,
) -> None:
    """更新观测当前状态行并追加一条状态事件（方案 §2.1: 覆盖不再抹掉过去）."""
    db.execute(
        "UPDATE observation_status SET state=?, decided_revision=?, decided_by=? "
        "WHERE user_id=? AND session_id=? AND mid=? AND quote=? AND metric=? AND cond_key=?",
        (state, decided_revision, decided_by, scope, session, mid, quote, metric, key),
    )
    append_event(
        db, scope, session, mid, quote, metric, key, state, decided_revision, decided_by,
        actor_kind,
    )


def record_observation(
    db: sqlite3.Connection,
    scope: str,
    session: str,
    mid: str,
    revision: int,
    obs: Observation,
) -> None:
    """一条观测入库后归位同键: 撤销判定相反的旧观测, 或被更新观测撤销自己.

    双向判定让终态与写入顺序无关（旧库回填的行序不保证）: 最新的判定最终
    保持活跃, 其余相反判定进撤销历史. 同 revision 的并列矛盾保留出处.
    """
    outer = db.in_transaction
    ensure_observation_status(db)
    key = cond_key(obs.conditions)
    db.execute(
        "INSERT OR IGNORE INTO observation_status VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        (
            scope,
            session,
            mid,
            obs.quote,
            obs.metric,
            key,
            int(obs.passed),
            revision,
            STATE_ACTIVE,
            revision,
            mid,
        ),
    )
    older = db.execute(
        "SELECT mid, quote FROM observation_status WHERE user_id=? AND session_id=? "
        "AND metric=? AND cond_key=? AND verdict<>? AND state=? AND revision<?",
        (scope, session, obs.metric, key, int(obs.passed), STATE_ACTIVE, revision),
    ).fetchall()
    for row in older:
        _set_state(
            db, scope, session, str(row["mid"]), str(row["quote"]), obs.metric, key,
            STATE_REVOKED, revision, mid,
        )
    newer = db.execute(
        "SELECT mid FROM observation_status WHERE user_id=? AND session_id=? "
        "AND metric=? AND cond_key=? AND verdict<>? AND state=? AND revision>?",
        (scope, session, obs.metric, key, int(obs.passed), STATE_ACTIVE, revision),
    ).fetchone()
    if newer is not None:
        _set_state(
            db, scope, session, mid, obs.quote, obs.metric, key,
            STATE_REVOKED, revision, str(newer["mid"]),
        )
    _commit_if_standalone(db, outer)


def _require_row(
    db: sqlite3.Connection,
    scope: str,
    session: str,
    mid: str,
    quote: str,
    metric: str,
    key: str,
    action: str,
) -> None:
    row = db.execute(
        "SELECT 1 FROM observation_status WHERE user_id=? AND session_id=? AND mid=? "
        "AND quote=? AND metric=? AND cond_key=?",
        (scope, session, mid, quote, metric, key),
    ).fetchone()
    if row is None:
        raise CodingMemoryValidationError(f"observation to {action} not found")


def _decide(
    db: sqlite3.Connection,
    scope: str,
    session: str,
    mid: str,
    quote: str,
    metric: str,
    key: str,
    state: str,
    decided_by: str,
    revision: int,
    action: str,
) -> None:
    outer = db.in_transaction
    ensure_observation_status(db)
    _require_row(db, scope, session, mid, quote, metric, key, action)
    _set_state(
        db, scope, session, mid, quote, metric, key, state, revision, decided_by,
        actor_kind=ACTOR_EXPLICIT,
    )
    _commit_if_standalone(db, outer)


def revoke_observation(
    db: sqlite3.Connection,
    scope: str,
    session: str,
    mid: str,
    quote: str,
    metric: str,
    cond_key: str,
    *,
    decided_by: str,
    revision: int,
) -> None:
    """显式撤销一条观测; 观测不存在属于调用方错误."""
    _decide(
        db, scope, session, mid, quote, metric, cond_key,
        STATE_REVOKED, decided_by, revision, "revoke",
    )


def repromote_observation(
    db: sqlite3.Connection,
    scope: str,
    session: str,
    mid: str,
    quote: str,
    metric: str,
    cond_key: str,
    *,
    decided_by: str,
    revision: int,
) -> None:
    """把一条已撤销观测重新置为活跃; 观测不存在属于调用方错误."""
    _decide(
        db, scope, session, mid, quote, metric, cond_key,
        STATE_ACTIVE, decided_by, revision, "repromote",
    )


def observation_history(
    db: sqlite3.Connection, scope: str, session: str, metric: str, cond_key: str
) -> list[dict[str, Any]]:
    """按写入序号返回同键观测全集, 含已撤销行与其状态, 供审计与 re-promote 决策."""
    ensure_observation_status(db)
    rows = db.execute(
        "SELECT mid, quote, verdict, revision, state, decided_revision, decided_by "
        "FROM observation_status WHERE user_id=? AND session_id=? AND metric=? "
        "AND cond_key=? ORDER BY revision, mid",
        (scope, session, metric, cond_key),
    ).fetchall()
    return [dict(row) for row in rows]


def revoked_keys(
    db: sqlite3.Connection,
    scope: str,
    sessions: list[str],
    as_of: AsOf | None,
) -> set[tuple[str, str, str, str]]:
    """返回查询口径下已撤销观测的 (mid, 引文, metric, 条件键) 集合.

    撤销按 ``observation_status_events`` 只追加事件回放: 取不晚于指定版本的
    最后一个决定, 之后的纠错（如 re-promote）不改变过去的回看结果.
    revision 口径直接比较写入序号; timestamp 口径折算为该时刻前最后可见请求
    的序号; 不带时序坐标视为当前视角.
    """
    ensure_observation_status(db)
    if not sessions:
        return set()
    if as_of is None:
        effective = 2**63 - 1
    elif as_of.revision is not None:
        effective = as_of.revision
    else:
        bound = as_of.timestamp if as_of.timestamp is not None else 2**63 - 1
        row = db.execute(
            "SELECT MAX(r.revision) FROM requests r JOIN messages m "
            "ON m.user_id=r.user_id AND m.request_id=r.request_id "
            "WHERE r.user_id=? AND m.timestamp IS NOT NULL AND m.timestamp<=?",
            (scope, bound),
        ).fetchone()
        effective = int(row[0]) if row and row[0] is not None else 0
    return revoked_keys_at(db, scope, sessions, effective)


def observation_event_history(
    db: sqlite3.Connection, scope: str, session: str, metric: str, cond_key: str
) -> list[dict[str, Any]]:
    """按追加顺序返回同键观测的全部状态事件, 供审计与按版本回放（§2.1）."""
    return event_history(db, scope, session, metric, cond_key)
