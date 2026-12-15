"""影子回放: 固定提案在事务提交后核对, 结果只进影子记录, 不动正式状态.

对应 01 第二阶段: ``scope_revision`` 档位 2 且注册了固定提案供给器时, 每次
写入提交后对供给器给出的消息对做提案校验与四项检查 (例外范围、平时范围、
无关主体、旧版本回看). 影子记录落在独立的 ``scope_shadow`` 表, 供 05 读取
拟变更与拒绝原因; 正式证据的顺序、内容、可见版本与状态与关闭时完全一致.
默认关闭且未注册供给器时本模块是空操作; 不创建任何模型客户端, 固定提案的
调用与等待记账为 0, 真实推理未测.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable
from typing import Any

from dmsa.memory.adapters.scope_proposal import (
    DISCARD,
    SHADOW_ONLY,
    MessagePair,
    Proposal,
    Verdict,
    validate_pair,
)
from dmsa.memory.kernel.scope_revision import visible_claims
from dmsa.observability import observe_count

# 固定提案供给器: (scope, revision) -> [(消息对, 提案)]; 默认未注册 = 空操作.
_PROVIDER: Callable[[str, int], list[tuple[MessagePair, Proposal]]] | None = None

SCOPE_SHADOW_SCHEMA = """
            CREATE TABLE IF NOT EXISTS scope_shadow(
              user_id TEXT NOT NULL, pair_id TEXT NOT NULL, revision INTEGER NOT NULL,
              action TEXT NOT NULL, op TEXT NOT NULL, reason TEXT NOT NULL,
              old_id TEXT NOT NULL, new_id TEXT NOT NULL, call_ms REAL NOT NULL,
              checks TEXT NOT NULL,
              PRIMARY KEY(user_id, pair_id, revision));
"""

__all__ = [
    "SCOPE_SHADOW_SCHEMA",
    "clear_proposal_provider",
    "ensure_shadow_table",
    "register_proposal_provider",
    "replay_after_commit",
    "shadow_records",
]


def register_proposal_provider(
    provider: Callable[[str, int], list[tuple[MessagePair, Proposal]]] | None,
) -> None:
    """注册固定提案供给器 (内部配置; 不改公共配置, 不建模型客户端)."""
    global _PROVIDER
    _PROVIDER = provider


def clear_proposal_provider() -> None:
    """注销供给器, 回到默认关闭."""
    register_proposal_provider(None)


def ensure_shadow_table(db: sqlite3.Connection) -> None:
    """确保影子记录表存在; 已存在时只读探测, 不破坏外层事务."""
    if db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='scope_shadow'"
    ).fetchone():
        return
    db.executescript(SCOPE_SHADOW_SCHEMA)


def replay_after_commit(store: Any, scope: str, revision: int) -> list[dict[str, Any]]:
    """事务提交后回放固定提案; 影子失败不得影响正式写入.

    供给器未注册时直接返回空 (零调用、零等待); 逐对校验后做四项范围检查,
    结果写进影子表并返回.
    """
    if _PROVIDER is None:
        return []
    try:
        pairs = list(_PROVIDER(scope, revision))
    except Exception:
        observe_count("dmsa.scope_shadow.provider_error", 1)
        return []
    records: list[dict[str, Any]] = []
    with store.lock:
        db = store.db
        ensure_shadow_table(db)
        for pair, proposal in pairs:
            verdict = validate_pair(db, scope, pair, proposal)
            checks = (
                _scope_checks(db, scope, pair)
                if verdict.action != DISCARD and verdict.action == SHADOW_ONLY
                else ()
            )
            records.append(_persist(db, scope, revision, pair, verdict, checks))
        db.commit()
    return records


def shadow_records(db: sqlite3.Connection, scope: str) -> list[dict[str, Any]]:
    """按提交版本返回影子记录; 交给 05 的拟变更与拒绝原因只读入口."""
    ensure_shadow_table(db)
    rows = db.execute(
        "SELECT * FROM scope_shadow WHERE user_id=? ORDER BY revision, pair_id", (scope,)
    ).fetchall()
    result: list[dict[str, Any]] = []
    for row in rows:
        result.append(
            {
                "pair_id": str(row["pair_id"]),
                "revision": int(row["revision"]),
                "action": str(row["action"]),
                "op": str(row["op"]),
                "reason": str(row["reason"]),
                "old_id": str(row["old_id"]),
                "new_id": str(row["new_id"]),
                "call_ms": float(row["call_ms"]),
                "checks": [list(item) for item in json.loads(str(row["checks"]) or "[]")],
            }
        )
    return result


def _persist(
    db: sqlite3.Connection,
    scope: str,
    revision: int,
    pair: MessagePair,
    verdict: Verdict,
    checks: tuple[tuple[str, bool], ...],
) -> dict[str, Any]:
    """写一行影子记录; 同对同版本重放幂等覆盖."""
    payload = json.dumps([list(item) for item in checks], ensure_ascii=False)
    db.execute(
        "INSERT INTO scope_shadow(user_id, pair_id, revision, action, op, reason, "
        "old_id, new_id, call_ms, checks) VALUES(?,?,?,?,?,?,?,?,?,?) "
        "ON CONFLICT(user_id, pair_id, revision) DO UPDATE SET "
        "action=excluded.action, op=excluded.op, reason=excluded.reason, "
        "call_ms=excluded.call_ms, checks=excluded.checks",
        (
            scope,
            pair.old_id,
            revision,
            verdict.action,
            verdict.op,
            verdict.reason,
            pair.old_id,
            pair.new_id,
            verdict.call_ms,
            payload,
        ),
    )
    return {
        "pair_id": pair.old_id,
        "revision": revision,
        "action": verdict.action,
        "op": verdict.op,
        "reason": verdict.reason,
        "checks": [list(item) for item in checks],
        "call_ms": verdict.call_ms,
    }


def _scope_checks(
    db: sqlite3.Connection, scope: str, pair: MessagePair
) -> tuple[tuple[str, bool], ...]:
    """四项范围检查: 例外范围 / 平时范围 / 无关主体 / 旧版本回看.

    影子不写库, 检查读取的是正式路径已按规则落好的状态: 例外范围内应是新
    值且旧值不再是现行结论; 平时 (范围外) 保留旧值; 无关主体断言不受影响;
    新写入之前的版本回看仍是旧值. 语境由新句 guard 反转一个维度得到.
    """
    from dmsa.memory.adapters.claim_sentences import parse_claims

    new_claims = parse_claims(pair.new_text, role="user", default_year=2026)
    old_claims = parse_claims(pair.old_text, role="user", default_year=2026)
    if not new_claims or not old_claims:
        return (("unparsable_pair", False),)
    new, old = new_claims[0], old_claims[0]
    guard_ctx = new.guard
    outside_ctx = _outside(guard_ctx)
    inside = visible_claims(db, scope, context=guard_ctx)
    outside = visible_claims(db, scope, context=outside_ctx)
    inside_values = {c.value for c in inside if c.modality != "uncertain"}
    outside_values = {c.value for c in outside if c.modality != "uncertain"}
    old_in_scope = [c for c in inside if c.value == old.value]
    old_hidden_or_limited = not old_in_scope or all(c.restricted_by for c in old_in_scope)
    unrelated = [c for c in inside if c.subject != new.subject]
    checks: list[tuple[str, bool]] = [
        ("exception_scope_new_value", new.value in inside_values),
        ("exception_scope_old_hidden", old_hidden_or_limited),
        ("ordinary_scope_keeps_old", old.value in outside_values),
        (
            "unrelated_subject_untouched",
            bool(unrelated) or not _has_other_subject(db, scope, new.subject),
        ),
    ]
    if pair.submitted_revision > 1:
        history = visible_claims(
            db, scope, known_rev=pair.submitted_revision - 1
        )
        checks.append(("history_view_keeps_old", old.value in {c.value for c in history}))
    return tuple(checks)


def _outside(guard: tuple[tuple[str, str], ...]) -> tuple[tuple[str, str], ...]:
    """把 guard 的第一个维度反转成可证冲突的语境; 空 guard 返回空语境."""
    if not guard:
        return ()
    key, value = guard[0]
    flipped = "05" if key == "month" and value == "04" else f"{value}#out"
    return ((key, flipped), *guard[1:])


def _has_other_subject(db: sqlite3.Connection, scope: str, subject: str) -> bool:
    row = db.execute(
        "SELECT 1 FROM scope_claims WHERE user_id=? AND subject<>? AND subject<>'' LIMIT 1",
        (scope, subject),
    ).fetchone()
    return row is not None
