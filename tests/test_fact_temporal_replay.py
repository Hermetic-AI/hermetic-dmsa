"""时间回放一致性测试（方案 §2.1: 纠错不得改写历史回看）.

覆盖验收口径: 多次撤销、恢复、迟到补录、双重支持、依赖级联之后逐版重查,
每一步保存的查询快照与最终重放结果完全一致; 并含方案原复现场景
（Paris → Berlin → 纠错恢复）在 ``CodingMemory`` 全链路上的回归.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from dmsa.memory import CodingMemory, SourceMessage
from dmsa.memory.adapters.fact_events import (
    ACTOR_BACKFILL,
    ACTOR_EXPLICIT,
    INACTIVE_STATES,
    append_event,
    backfill_events_from_status,
    event_history,
    fact_state_at,
)
from dmsa.memory.adapters.fact_supersede import (
    STATE_ACTIVE,
    STATE_REVOKED,
    fact_history,
    repromote,
    revoke,
)
from dmsa.memory.adapters.fact_support import (
    STATE_RECOMPUTED,
    STATE_STALE,
    record_support,
)
from dmsa.memory.adapters.text import fact_hits, index_fact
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


def ask_at(db: sqlite3.Connection, revision: int | None) -> list[str]:
    """按版本回看居住地, 返回命中正文列表."""
    hits = fact_hits(db, SCOPE, "where does alice live", 5, "2025-01-01", revision)
    return [hit.content for hit in hits] if hits else []


def fact_bodies(db: sqlite3.Connection, subject: str, relation: str) -> dict[str, str]:
    """返回同键事实的 mid → 原文映射, 供显式决定使用."""
    return {str(row["mid"]): str(row["body"]) for row in fact_history(db, SCOPE, subject, relation)}


def test_inactive_state_names_match_support_constants() -> None:
    """边界条件: 事件表 SQL 里的失效状态与 fact_support 常量一致, 防止两处漂移."""
    assert INACTIVE_STATES == (STATE_REVOKED, STATE_STALE)


def test_correction_does_not_rewrite_revision_two_view() -> None:
    """正常路径: rev2 撤销 Paris、rev3 纠错恢复后, 回看 rev2 仍是 Berlin."""
    db = make_db()
    write(db, "m1", 1, "Alice lives in Paris from 2020-01-01.")
    write(db, "m2", 2, "Alice lives in Berlin.")
    assert [text for text in ask_at(db, 2) if "Berlin" in text]
    bodies = fact_bodies(db, "alice", "home")
    revoke(db, SCOPE, "m2", bodies["m2"], decided_by="m3", revision=3)
    repromote(db, SCOPE, "m1", bodies["m1"], decided_by="m3", revision=3)
    joined_at_2 = "\n".join(ask_at(db, 2))
    assert "Berlin" in joined_at_2
    assert "Paris" not in joined_at_2
    joined_at_3 = "\n".join(ask_at(db, 3))
    assert "Paris" in joined_at_3
    assert "Berlin" not in joined_at_3
    assert any("Paris" in text for text in ask_at(db, 1))
    assert any("Paris" in text for text in ask_at(db, None))


def test_restored_fact_keeps_past_revision_empty() -> None:
    """正常路径: rev2 撤销使查询为空, rev3 恢复后回看 rev2 仍为空."""
    db = make_db()
    write(db, "m1", 1, "Alice lives in Paris.")
    bodies = fact_bodies(db, "alice", "home")
    assert ask_at(db, 2)
    revoke(db, SCOPE, "m1", bodies["m1"], decided_by="m2", revision=2)
    assert ask_at(db, 2) == []
    repromote(db, SCOPE, "m1", bodies["m1"], decided_by="m3", revision=3)
    assert ask_at(db, 2) == []
    assert ask_at(db, 3)


def test_event_log_records_actor_and_order() -> None:
    """正常路径: 每次决定各追加一行事件, actor_kind 区分自动与显式、可审计."""
    db = make_db()
    write(db, "m1", 1, "Alice lives in Paris from 2020-01-01.")
    write(db, "m2", 2, "Alice lives in Berlin.")
    bodies = fact_bodies(db, "alice", "home")
    revoke(db, SCOPE, "m2", bodies["m2"], decided_by="m3", revision=3)
    repromote(db, SCOPE, "m1", bodies["m1"], decided_by="m3", revision=3)
    m1_events = event_history(db, SCOPE, "m1", bodies["m1"])
    assert [str(row["actor_kind"]) for row in m1_events] == ["system", ACTOR_EXPLICIT]
    assert [str(row["state"]) for row in m1_events] == [STATE_REVOKED, STATE_ACTIVE]
    m2_events = event_history(db, SCOPE, "m2", bodies["m2"])
    assert len(m2_events) == 1
    assert str(m2_events[0]["actor_kind"]) == ACTOR_EXPLICIT
    assert str(m2_events[0]["state"]) == STATE_REVOKED
    assert fact_state_at(db, SCOPE, "m1", bodies["m1"], 2) == STATE_REVOKED
    assert fact_state_at(db, SCOPE, "m1", bodies["m1"], 3) == STATE_ACTIVE
    assert fact_state_at(db, SCOPE, "m9", "ghost", 9) == STATE_ACTIVE


def test_late_backfill_does_not_touch_past_revisions() -> None:
    """边界条件: 迟到补录(内容早于当下、写入版本是当下)不改变过去版本回看."""
    db = make_db()
    write(db, "m1", 1, "Alice lives in Paris from 2020-01-01.")
    write(db, "m2", 2, "Alice lives in Berlin.")
    bodies = fact_bodies(db, "alice", "home")
    revoke(db, SCOPE, "m2", bodies["m2"], decided_by="m3", revision=3)
    repromote(db, SCOPE, "m1", bodies["m1"], decided_by="m3", revision=3)
    snapshots: dict[int, list[str]] = {rev: ask_at(db, rev) for rev in (1, 2, 3)}
    write(db, "m4", 4, "Alice lives in Rome since 2018-05-01.")
    assert {rev: ask_at(db, rev) for rev in (1, 2, 3)} == snapshots
    assert any("Rome" in text for text in ask_at(db, 4))


def test_backfill_is_idempotent_and_marks_history_unknown() -> None:
    """边界条件: 旧库回填幂等; backfill 只证明自该版本起状态如此, 不伪造更早历史."""
    db = make_db()
    db.execute("INSERT INTO fact_status VALUES('u1','m1','body','revoked',5,'m2')")
    assert backfill_events_from_status(db) == 1
    assert backfill_events_from_status(db) == 0
    events = event_history(db, SCOPE, "m1", "body")
    assert len(events) == 1
    assert str(events[0]["actor_kind"]) == ACTOR_BACKFILL
    assert int(events[0]["decided_revision"]) == 5
    assert fact_state_at(db, SCOPE, "m1", "body", 5) == STATE_REVOKED
    assert fact_state_at(db, SCOPE, "m1", "body", 4) == STATE_ACTIVE


def test_dual_support_and_cascade_replay_per_revision() -> None:
    """正常路径: 双重支持撤销一条前提派生转重算, 级联撤销转 stale, 逐版重放与快照一致."""
    db = make_db()
    p1, p2 = "Alice lives in Paris.", "Bob reports to Alice."
    d_body = "Carol lives in Paris."
    write(db, "m1", 1, p1)
    write(db, "m2", 2, d_body)
    write(db, "m3", 3, p2)
    record_support(db, SCOPE, "m2", d_body, [("m1", p1), ("m3", p2)], "strong")

    def ask_carol(revision: int) -> list[str]:
        hits = fact_hits(db, SCOPE, "where does carol live", 5, "2025-01-01", revision)
        return [hit.content for hit in hits] if hits else []

    early = {rev: ask_carol(rev) for rev in (1, 2, 3)}
    assert any("Carol" in text for text in early[2])
    # rev4: Berlin 撤销前提 m1, 派生事实仍有独立支持 m3 → 重算, 回看不变.
    write(db, "m4", 4, "Alice lives in Berlin.")
    assert fact_state_at(db, SCOPE, "m2", d_body, 4) == STATE_RECOMPUTED
    at_four = ask_carol(4)
    assert {rev: ask_carol(rev) for rev in (1, 2, 3)} == early
    # rev5: 显式撤销另一条前提 m3, 派生事实失去全部支持 → stale, rev5 起剔除.
    bodies = fact_bodies(db, "bob", "manager")
    revoke(db, SCOPE, "m3", bodies["m3"], decided_by="audit-5", revision=5)
    assert fact_state_at(db, SCOPE, "m2", d_body, 5) == STATE_STALE
    assert ask_carol(5) == []
    # rev6: 纠错恢复 m3, 派生事实重算恢复, 但 rev1–5 的回看不受影响.
    repromote(db, SCOPE, "m3", bodies["m3"], decided_by="audit-6", revision=6)
    assert fact_state_at(db, SCOPE, "m2", d_body, 6) == STATE_RECOMPUTED
    final = {rev: ask_carol(rev) for rev in (1, 2, 3, 4, 5, 6)}
    assert {rev: final[rev] for rev in (1, 2, 3)} == early
    assert final[4] == at_four
    assert final[5] == []
    assert any("Carol" in text for text in final[6])


def test_append_event_sequence_increments_per_fact() -> None:
    """边界条件: 同一事实的 event_seq 单调递增, 不同事实互不影响."""
    db = make_db()
    assert append_event(db, SCOPE, "m1", "b1", "revoked", 1, "x", "system") == 0
    assert append_event(db, SCOPE, "m1", "b1", "active", 2, "y", "explicit") == 1
    assert append_event(db, SCOPE, "m2", "b2", "active", 2, "y", "explicit") == 0
    rows = event_history(db, SCOPE, "m1", "b1")
    assert [int(row["event_seq"]) for row in rows] == [0, 1]


def test_coding_memory_full_chain_revision_replay(tmp_path: Path) -> None:
    """端到端: 方案 §2.1 原复现场景在 CodingMemory 全链路上逐版重查一致.

    | 版本 | 当时发生的事 | 回看应得 |
    | 1 | 记录 Alice 住巴黎 | 巴黎 |
    | 2 | 记录搬到柏林 | 柏林 |
    | 3 | 确认搬家消息有误, 恢复旧记录 | 巴黎 |
    """
    snapshots: dict[int, list[str]] = {}
    mem = CodingMemory(tmp_path / "time-replay.sqlite")
    try:
        mem.add("r1", "u", "s1", [SourceMessage("user", "Alice lives in Paris from 2020-01-01.")])

        def ask(revision: int) -> list[str]:
            hits = mem.views.resolve(
                "where does alice live", "u", "", 5, (), "2025-01-01", revision
            )
            return [hit.content.split("] ", 1)[-1] for hit in hits or []]

        snapshots[1] = ask(1)
        assert any("Paris" in text for text in snapshots[1])
        mem.add("r2", "u", "s2", [SourceMessage("user", "Alice lives in Berlin.")])
        snapshots[2] = ask(2)
        assert any("Berlin" in text for text in snapshots[2])
        mem.add("r3", "u", "s3", [SourceMessage("user", "The move was reported in error.")])
        by_revision = {
            int(row["revision"]): (str(row["mid"]), str(row["body"]))
            for row in fact_history(mem.store.db, "u", "alice", "home")
        }
        revoke(mem.store.db, "u", *by_revision[2], decided_by="r3", revision=3)
        repromote(mem.store.db, "u", *by_revision[1], decided_by="r3", revision=3)
        snapshots[3] = ask(3)
        assert any("Paris" in text for text in snapshots[3])
        assert not any("Berlin" in text for text in snapshots[3])
        replayed = {rev: ask(rev) for rev in (1, 2, 3)}
        assert replayed == snapshots, "历史回看被纠错改写"
        assert any("Berlin" in text for text in replayed[2])
        assert not any("Paris" in text for text in replayed[2])
    finally:
        mem.close()
