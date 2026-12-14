"""派生事实支持边失效传播的行为测试（F2: stale / 重算 / uncertain）.

覆盖: 唯一强支持撤销 → stale 且查询剔除、独立支持 → 重算且照常返回、
弱依赖 → uncertain 且保留、re-promote 与显式重算的恢复通道、
显式 revoked 不被传播覆盖、多级级联与成环收敛、登记校验.
"""

from __future__ import annotations

import sqlite3

import pytest

from dmsa.memory.adapters.fact_supersede import fact_history, repromote, revoke
from dmsa.memory.adapters.fact_support import (
    STATE_RECOMPUTED,
    STATE_REVOKED,
    STATE_STALE,
    STATE_UNCERTAIN,
    propagate,
    recompute,
    record_support,
)
from dmsa.memory.adapters.text import fact_hits, index_fact
from dmsa.memory.coding.models import CodingMemoryValidationError, SourceMessage

SCOPE = "u1"
P_BODY = "Alice lives in Paris."
D_BODY = "Carol lives in Paris."
P2_BODY = "Bob reports to Alice."


def make_db() -> sqlite3.Connection:
    """建一个带全量 schema 的内存库, 行按字典访问."""
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    from dmsa.memory.coding.schema import SCHEMA

    db.executescript(SCHEMA)
    return db


def write(db: sqlite3.Connection, mid: str, revision: int, text: str) -> None:
    """按写入链路的形态落一条 user 消息并抽取事实."""
    index_fact(db, SCOPE, mid, revision, SourceMessage("user", text, 1_700_000_000))


def ask(db: sqlite3.Connection, query: str = "where does carol live") -> list[str]:
    """返回命中的正文列表."""
    hits = fact_hits(db, SCOPE, query, 5, "2025-01-01", None)
    return [hit.content for hit in hits] if hits else []


def states(db: sqlite3.Connection, subject: str, relation: str) -> dict[str, str]:
    """返回同键事实的当前状态映射."""
    return {row["mid"]: row["state"] for row in fact_history(db, SCOPE, subject, relation)}


def test_unique_strong_support_revoked_makes_derived_stale() -> None:
    """唯一强支持被撤销后派生事实转 stale, 查询剔除."""
    db = make_db()
    write(db, "m1", 1, P_BODY)
    write(db, "m2", 2, D_BODY)
    record_support(db, SCOPE, "m2", D_BODY, [("m1", P_BODY)], "strong")
    write(db, "m3", 3, "Alice lives in Berlin.")
    assert states(db, "carol", "home") == {"m2": STATE_STALE}
    assert ask(db) == []
    assert any("Berlin" in text for text in ask(db, "where does alice live"))


def test_independent_support_recomputes() -> None:
    """撤销一条前提但仍有独立支持时, 派生事实重算并照常返回."""
    db = make_db()
    write(db, "m1", 1, P_BODY)
    write(db, "m2", 2, D_BODY)
    write(db, "m4", 4, P2_BODY)
    record_support(db, SCOPE, "m2", D_BODY, [("m1", P_BODY), ("m4", P2_BODY)], "strong")
    write(db, "m3", 3, "Alice lives in Berlin.")
    assert states(db, "carol", "home") == {"m2": STATE_RECOMPUTED}
    assert any("Paris" in text for text in ask(db))


def test_weak_only_support_uncertain_kept_in_query() -> None:
    """只剩弱依赖时转 uncertain, 查询保留但不升级."""
    db = make_db()
    write(db, "m1", 1, P_BODY)
    write(db, "m2", 2, D_BODY)
    record_support(db, SCOPE, "m2", D_BODY, [("m1", P_BODY)], "weak")
    write(db, "m3", 3, "Alice lives in Berlin.")
    assert states(db, "carol", "home") == {"m2": STATE_UNCERTAIN}
    assert any("Paris" in text for text in ask(db))


def test_repromote_restores_derived() -> None:
    """前提 re-promote 后派生事实按同一规则恢复为重算."""
    db = make_db()
    write(db, "m1", 1, P_BODY)
    write(db, "m2", 2, D_BODY)
    record_support(db, SCOPE, "m2", D_BODY, [("m1", P_BODY)], "strong")
    write(db, "m3", 3, "Alice lives in Berlin.")
    assert states(db, "carol", "home") == {"m2": STATE_STALE}
    repromote(db, SCOPE, "m1", P_BODY, decided_by="manual", revision=5)
    assert states(db, "carol", "home") == {"m2": STATE_RECOMPUTED}
    assert any("Paris" in text for text in ask(db))


def test_recompute_recovers_with_new_support() -> None:
    """补登记独立支持后可显式重算恢复; 显式 revoked 不被传播覆盖."""
    db = make_db()
    write(db, "m1", 1, P_BODY)
    write(db, "m2", 2, D_BODY)
    record_support(db, SCOPE, "m2", D_BODY, [("m1", P_BODY)], "strong")
    write(db, "m3", 3, "Alice lives in Berlin.")
    write(db, "m4", 4, P2_BODY)
    record_support(db, SCOPE, "m2", D_BODY, [("m4", P2_BODY)], "strong")
    assert recompute(db, SCOPE, "m2", D_BODY, decided_by="manual", revision=6) == STATE_RECOMPUTED
    revoke(db, SCOPE, "m2", D_BODY, decided_by="manual", revision=7)
    propagate(db, SCOPE, "m4", P2_BODY, 8)
    assert states(db, "carol", "home") == {"m2": STATE_REVOKED}
    with pytest.raises(CodingMemoryValidationError):
        recompute(db, SCOPE, "m2", D_BODY, decided_by="manual", revision=9)


def test_cascade_and_cycle_converge() -> None:
    """多级级联把失效传到下游; 支持边成环时收敛不悬挂."""
    db = make_db()
    write(db, "m1", 1, P_BODY)
    write(db, "m2", 2, D_BODY)
    write(db, "m4", 4, "Dave lives in Paris.")
    record_support(db, SCOPE, "m2", D_BODY, [("m1", P_BODY)], "strong")
    record_support(db, SCOPE, "m4", "Dave lives in Paris.", [("m2", D_BODY)], "strong")
    record_support(db, SCOPE, "m2", D_BODY, [("m4", "Dave lives in Paris.")], "strong")
    write(db, "m3", 3, "Alice lives in Berlin.")
    assert states(db, "carol", "home") == {"m2": STATE_STALE}
    assert states(db, "dave", "home") == {"m4": STATE_STALE}
    changed = propagate(db, SCOPE, "m1", P_BODY, 9)
    assert changed == []


def test_record_support_validation() -> None:
    """登记边的异常路径与幂等."""
    db = make_db()
    write(db, "m1", 1, P_BODY)
    write(db, "m2", 2, D_BODY)
    assert record_support(db, SCOPE, "m2", D_BODY, [("m1", P_BODY)]) == 1
    assert record_support(db, SCOPE, "m2", D_BODY, [("m1", P_BODY)]) == 0
    with pytest.raises(CodingMemoryValidationError):
        record_support(db, SCOPE, "m2", D_BODY, [("m1", P_BODY)], "medium")
    with pytest.raises(CodingMemoryValidationError):
        record_support(db, SCOPE, "m2", D_BODY, [])
    with pytest.raises(CodingMemoryValidationError):
        record_support(db, SCOPE, "m9", "nope", [("m1", P_BODY)])
    with pytest.raises(CodingMemoryValidationError):
        record_support(db, SCOPE, "m2", D_BODY, [("m9", "nope")])
