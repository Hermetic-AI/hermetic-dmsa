"""事实层同键撤销与 re-promote 的行为测试（E2: 同键有效性替换）.

覆盖: 新状态撤销旧状态、有界时间窗不撤销长期事实、计划迁移保留旧断言、
re-promote 纠错通道、撤销历史审计、以及 as-of 序号下撤销不回溯.
"""

from __future__ import annotations

import sqlite3

import pytest

from dmsa.memory.adapters.fact_supersede import (
    STATE_ACTIVE,
    STATE_REVOKED,
    fact_history,
    reconcile_on_insert,
    repromote,
    revoke,
)
from dmsa.memory.adapters.text import fact_hits, index_fact
from dmsa.memory.coding.models import CodingMemoryValidationError, SourceMessage
from dmsa.memory.coding.schema import SCHEMA

SCOPE = "u1"


def make_db() -> sqlite3.Connection:
    """建一个带全量 schema 的内存库, 行按字典访问."""
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    db.executescript(SCHEMA)
    return db


def write(db: sqlite3.Connection, mid: str, revision: int, text: str) -> None:
    """按写入链路的形态落一条 user 消息并抽取事实."""
    index_fact(db, SCOPE, mid, revision, SourceMessage("user", text, 1_700_000_000))


def ask(db: sqlite3.Connection, day: str, revision: int | None = None) -> list[str]:
    """问居住地, 返回命中的正文列表."""
    hits = fact_hits(db, SCOPE, "where does alice live", 5, day, revision)
    return [hit.content for hit in hits] if hits else []


def test_newer_open_state_revokes_older() -> None:
    """正常路径: 无日期的新状态撤销旧状态, 原文保留在撤销历史里."""
    db = make_db()
    write(db, "m1", 1, "Alice lives in Paris from 2020-01-01.")
    write(db, "m2", 2, "Alice lives in Berlin.")
    answers = ask(db, "2025-01-01")
    assert any("Berlin" in text for text in answers)
    assert not any("Paris" in text for text in answers)
    history = fact_history(db, SCOPE, "alice", "home")
    states = {row["mid"]: row["state"] for row in history}
    assert states == {"m1": STATE_REVOKED, "m2": STATE_ACTIVE}
    assert history[0]["decided_by"] == "m2"


def test_bounded_window_does_not_revoke_long_term_fact() -> None:
    """边界条件: 有界时间窗是覆盖层, 长期事实在窗口外仍然可见且不被撤销."""
    db = make_db()
    write(db, "m1", 1, "Alice lives in Paris from 2020-01-01.")
    write(db, "m2", 2, "Alice temporarily lives in Berlin from 2024-03-04 until 2024-03-11.")
    assert any("Paris" in text for text in ask(db, "2025-01-01"))
    assert all(row["state"] == STATE_ACTIVE for row in fact_history(db, SCOPE, "alice", "home"))


def test_dated_plans_serialize_without_revocation() -> None:
    """边界条件: 新断言带更晚起始日期是计划迁移, 旧断言保留, 查询按日期分流."""
    db = make_db()
    write(db, "m1", 1, "Alice lives in Paris from 2020-01-01.")
    write(db, "m2", 2, "Alice lives in Berlin from 2024-06-01.")
    assert any("Paris" in text for text in ask(db, "2023-01-01"))
    assert any("Berlin" in text for text in ask(db, "2025-01-01"))
    assert all(row["state"] == STATE_ACTIVE for row in fact_history(db, SCOPE, "alice", "home"))


def test_repromote_after_error_correction() -> None:
    """正常路径: 撤销误报再 re-promote 旧事实, 查询回到旧值."""
    db = make_db()
    write(db, "m1", 1, "Alice lives in Paris from 2020-01-01.")
    write(db, "m2", 2, "Alice lives in Berlin.")
    revoke(db, SCOPE, "m2", "Alice lives in Berlin.", decided_by="m3", revision=3)
    repromote(
        db,
        SCOPE,
        "m1",
        "Alice lives in Paris from 2020-01-01.",
        decided_by="m3",
        revision=3,
    )
    answers = ask(db, "2025-01-01")
    assert any("Paris" in text for text in answers)
    assert not any("Berlin" in text for text in answers)


def test_revocation_is_invisible_before_its_revision() -> None:
    """边界条件: as-of 序号早于撤销决定时, 旧事实仍然可见."""
    db = make_db()
    write(db, "m1", 1, "Alice lives in Paris from 2020-01-01.")
    write(db, "m2", 2, "Alice lives in Berlin.")
    assert any("Paris" in text for text in ask(db, "2025-01-01", revision=1))


def test_reconcile_is_order_independent_for_replay() -> None:
    """边界条件: 旧库回填乱序时, 终态仍是最新断言活跃（双向判定）."""
    db = make_db()
    write(db, "m2", 2, "Alice lives in Berlin.")
    write(db, "m1", 1, "Alice lives in Paris from 2020-01-01.")
    answers = ask(db, "2025-01-01")
    assert any("Berlin" in text for text in answers)
    assert not any("Paris" in text for text in answers)


def test_missing_fact_raises() -> None:
    """异常路径: 撤销/复活不存在的事实是调用方错误."""
    db = make_db()
    with pytest.raises(CodingMemoryValidationError, match="not found"):
        revoke(db, SCOPE, "ghost", "nope", decided_by="m", revision=1)
    with pytest.raises(CodingMemoryValidationError, match="not found"):
        repromote(db, SCOPE, "ghost", "nope", decided_by="m", revision=1)


def test_same_revision_parallel_contradictions_kept() -> None:
    """边界条件: 同一写入序号的并列矛盾保留出处, 不互相撤销."""
    db = make_db()
    write(db, "m1", 1, "Alice lives in Paris.\nAlice lives in Rome.")
    hits = ask(db, "2025-01-01")
    joined = "\n".join(hits)
    assert "Paris" in joined
    assert "Rome" in joined
    assert reconcile_on_insert(
        db,
        SCOPE,
        mid="m1",
        body="Alice lives in Paris.",
        revision=1,
        subject="alice",
        relation="home",
        value="paris",
        valid_from="",
    ) == 0
