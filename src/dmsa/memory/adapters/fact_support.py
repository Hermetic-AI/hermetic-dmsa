"""派生事实的支持边与失效传播: 前提状态变化后派生事实转 stale/重算/uncertain.

对应 ``docs/note/innovation-and-backlog-summary-1205.md`` F2 后半段:
「撤销强依赖唯一支持边后派生事实转 stale, 有独立支持则重算, 弱依赖转 uncertain」。
派生本身由上层显式完成, 本模块只负责登记支持边与确定性传播, 不需要模型参与:

- 派生事实仍有活跃支持边(独立支持)→ ``recomputed``(重算, 查询照常返回);
- 唯一强支持失效且无任何活跃支持边 → ``stale``(失效, 查询剔除, 待重算);
- 只剩弱依赖且无活跃支持边 → ``uncertain``(存疑, 查询保留但不升级).

活跃支持 = 前提状态为 active/recomputed 且沿支持边回溯能落地到无派生的
活跃前提; 成环或整条支持链失效都算无支持. 显式 ``revoked`` 是更强的人工决定,
传播不覆盖; 前提 re-promote 或 :func:`recompute` 后派生事实按同一规则恢复.
状态行沿用 ``fact_status``, 决定带 revision, 事实原文永不删除; 每次决定同时
追加到 ``fact_status_events`` 只追加事件表, 派生事实的传播决定也逐条入账,
历史回看按版本重放事件, 不会被后续纠错改写.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Sequence
from typing import Any

from dmsa.memory.adapters.fact_events import (
    ACTOR_EXPLICIT,
    ACTOR_SYSTEM,
    append_event,
    ensure_event_table,
)
from dmsa.memory.coding.models import CodingMemoryValidationError
from dmsa.memory.coding.schema import FACT_STATUS_SCHEMA, FACT_SUPPORT_SCHEMA

STATE_ACTIVE = "active"
STATE_REVOKED = "revoked"
STATE_STALE = "stale"
STATE_UNCERTAIN = "uncertain"
STATE_RECOMPUTED = "recomputed"

STRENGTH_STRONG = "strong"
STRENGTH_WEAK = "weak"
STRENGTHS = (STRENGTH_STRONG, STRENGTH_WEAK)
_SUPPORTING_STATES = (STATE_ACTIVE, STATE_RECOMPUTED)


def ensure_support_table(db: sqlite3.Connection) -> None:
    """确保状态表、事件表与支持边表存在; 旧库在首次读写时补齐.

    表已存在时只读探测, 避免 executescript 的隐式 COMMIT 破坏外层事务.
    """
    if db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='fact_support'"
    ).fetchone():
        ensure_event_table(db)
        return
    db.executescript(FACT_STATUS_SCHEMA + FACT_SUPPORT_SCHEMA)
    ensure_event_table(db)


def _commit_if_standalone(db: sqlite3.Connection, outer: bool) -> None:
    """独立调用收口隐式事务; 外层事务内的调用保持原子性不动."""
    if not outer and db.in_transaction:
        db.commit()


def set_state(
    db: sqlite3.Connection,
    scope: str,
    mid: str,
    body: str,
    state: str,
    revision: int,
    decided_by: str,
    *,
    actor_kind: str = ACTOR_SYSTEM,
) -> None:
    """写入事实的当前状态行并追加一条状态事件; 事实原文不动.

    当前 ``fact_status`` 行只加速最新查询; 历史回看读事件表
    (:func:`dmsa.memory.adapters.fact_events.fact_state_at`), 后续决定不会
    覆盖过去的回看结果.
    """
    db.execute(
        "INSERT INTO fact_status VALUES(?,?,?,?,?,?) "
        "ON CONFLICT(user_id, mid, body) DO UPDATE SET "
        "state=excluded.state, decided_revision=excluded.decided_revision, "
        "decided_by=excluded.decided_by",
        (scope, mid, body, state, revision, decided_by),
    )
    append_event(db, scope, mid, body, state, revision, decided_by, actor_kind)


def record_support(
    db: sqlite3.Connection,
    scope: str,
    derived_mid: str,
    derived_body: str,
    supports: Sequence[tuple[str, str]],
    strength: str = STRENGTH_STRONG,
) -> int:
    """为一条派生事实登记支持边, 返回新增边数.

    派生事实与每个前提都必须已存在于 ``temporal_facts``; ``strength`` 只有
    strong/weak 两种. 同一对边重复登记幂等.
    """
    outer = db.in_transaction
    ensure_support_table(db)
    if strength not in STRENGTHS:
        raise CodingMemoryValidationError("support strength must be strong or weak")
    if not supports:
        raise CodingMemoryValidationError("supports must not be empty")
    if not _fact_exists(db, scope, derived_mid, derived_body):
        raise CodingMemoryValidationError("derived fact not found")
    added = 0
    for support_mid, support_body in supports:
        if not _fact_exists(db, scope, support_mid, support_body):
            raise CodingMemoryValidationError("support fact not found")
        added += db.execute(
            "INSERT OR IGNORE INTO fact_support VALUES(?,?,?,?,?,?)",
            (scope, derived_mid, derived_body, support_mid, support_body, strength),
        ).rowcount
    _commit_if_standalone(db, outer)
    return added


def propagate(
    db: sqlite3.Connection,
    scope: str,
    mid: str,
    body: str,
    revision: int,
    *,
    decided_by: str = "",
) -> list[dict[str, Any]]:
    """前提状态变化后传播到依赖它的派生事实, 返回状态发生变化的派生事实.

    逐层级联直到稳定: 派生事实状态变化后继续向下游传播, 依赖成环时收敛不悬挂.
    显式 ``revoked`` 的派生事实不被传播覆盖.
    """
    outer = db.in_transaction
    ensure_support_table(db)
    marker = decided_by or f"support:{mid}"
    affected: set[tuple[str, str]] = set()
    queue = [(mid, body)]
    while queue:
        premise = queue.pop()
        for derived_mid, derived_body, _ in _dependents_of(db, scope, *premise):
            if (derived_mid, derived_body) not in affected:
                affected.add((derived_mid, derived_body))
                queue.append((derived_mid, derived_body))
    changed: dict[tuple[str, str], dict[str, Any]] = {}
    for _ in range(len(affected) + 1):
        moved = False
        for derived_mid, derived_body in sorted(affected):
            if _state_of(db, scope, derived_mid, derived_body) == STATE_REVOKED:
                continue
            state = _derive_state(db, scope, derived_mid, derived_body)
            if state == _state_of(db, scope, derived_mid, derived_body):
                continue
            set_state(db, scope, derived_mid, derived_body, state, revision, marker)
            changed[(derived_mid, derived_body)] = {
                "mid": derived_mid,
                "body": derived_body,
                "state": state,
            }
            moved = True
        if not moved:
            break
    _commit_if_standalone(db, outer)
    return list(changed.values())


def recompute(
    db: sqlite3.Connection,
    scope: str,
    mid: str,
    body: str,
    *,
    decided_by: str,
    revision: int,
) -> str:
    """显式重算一条派生事实的状态并传播, 返回重算后的状态.

    派生事实必须已登记支持边; 显式 ``revoked`` 的事实要先 re-promote, 不允许
    被重算静默覆盖.
    """
    outer = db.in_transaction
    ensure_support_table(db)
    if not _edges(db, scope, mid, body):
        raise CodingMemoryValidationError("fact has no support edges")
    if _state_of(db, scope, mid, body) == STATE_REVOKED:
        raise CodingMemoryValidationError("revoked fact must be repromoted first")
    state = _derive_state(db, scope, mid, body)
    set_state(db, scope, mid, body, state, revision, decided_by, actor_kind=ACTOR_EXPLICIT)
    propagate(db, scope, mid, body, revision, decided_by=decided_by)
    _commit_if_standalone(db, outer)
    return state


def _fact_exists(db: sqlite3.Connection, scope: str, mid: str, body: str) -> bool:
    return (
        db.execute(
            "SELECT 1 FROM temporal_facts WHERE user_id=? AND mid=? AND body=?",
            (scope, mid, body),
        ).fetchone()
        is not None
    )


def _state_of(db: sqlite3.Connection, scope: str, mid: str, body: str) -> str:
    row = db.execute(
        "SELECT state FROM fact_status WHERE user_id=? AND mid=? AND body=?",
        (scope, mid, body),
    ).fetchone()
    return str(row["state"]) if row else STATE_ACTIVE


def _supporting(db: sqlite3.Connection, scope: str, mid: str, body: str) -> bool:
    return _state_of(db, scope, mid, body) in _SUPPORTING_STATES


def _edges(
    db: sqlite3.Connection, scope: str, derived_mid: str, derived_body: str
) -> list[tuple[str, str, str]]:
    rows = db.execute(
        "SELECT support_mid, support_body, strength FROM fact_support "
        "WHERE user_id=? AND derived_mid=? AND derived_body=?",
        (scope, derived_mid, derived_body),
    ).fetchall()
    return [(str(r["support_mid"]), str(r["support_body"]), str(r["strength"])) for r in rows]


def _dependents_of(
    db: sqlite3.Connection, scope: str, mid: str, body: str
) -> list[tuple[str, str, str]]:
    rows = db.execute(
        "SELECT derived_mid, derived_body, strength FROM fact_support "
        "WHERE user_id=? AND support_mid=? AND support_body=?",
        (scope, mid, body),
    ).fetchall()
    return [(str(r["derived_mid"]), str(r["derived_body"]), str(r["strength"])) for r in rows]


def _supported(
    db: sqlite3.Connection, scope: str, mid: str, body: str, seen: frozenset[tuple[str, str]]
) -> bool:
    """前提是否仍有落地支持: 沿支持边回溯, 成环或全部失效才算无支持."""
    if not _supporting(db, scope, mid, body):
        return False
    key = (mid, body)
    edges = _edges(db, scope, mid, body)
    if not edges:
        return True
    if key in seen:
        return False
    return any(
        _supported(db, scope, support_mid, support_body, seen | {key})
        for support_mid, support_body, _ in edges
    )


def _derive_state(db: sqlite3.Connection, scope: str, mid: str, body: str) -> str:
    strong = False
    for support_mid, support_body, strength in _edges(db, scope, mid, body):
        if _supported(db, scope, support_mid, support_body, frozenset()):
            return STATE_RECOMPUTED
        strong = strong or strength == STRENGTH_STRONG
    return STATE_STALE if strong else STATE_UNCERTAIN
