"""01 与 05 的同版冲突、跨版替换、时间和重试契约。"""

from pathlib import Path

import pytest

from dmsa.memory.coding import CodingMemory, SourceMessage
from dmsa.memory.coding.scope_store import index_claims
from dmsa.memory.kernel.scope_revision import revision_changes, visible_claims
from tests.test_scope_local_updates import COFFEE, MILK, REST, WORK, add
from tests.test_support_state import fact_rows, shown

LISBON = "Carol lives in Lisbon."
MADRID = "Carol lives in Madrid."


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("split", [False, True])
def test_dispute_until_next_request(tmp_path: Path, reverse: bool, split: bool) -> None:
    """同一版本无先后，跨版本可解决争议，重试与重开不追加事件。"""
    path = tmp_path / "db"
    lines = [MADRID, LISBON] if reverse else [LISBON, MADRID]
    messages = [SourceMessage("user", s) for s in (lines if split else ["\n".join(lines)])]
    mem = CodingMemory(path)
    try:
        for _ in range(2):
            assert mem.add("a", "u", "s", messages) == 1
        db = mem.store.db
        assert revision_changes(db, "u") == []
        assert db.execute("SELECT count(*) FROM fact_status_events").fetchone()[0] == 0
        for city in ("lisbon", "madrid"):
            (node,) = fact_rows(mem, city)
            assert shown(mem, node) == ("disputed", "conflict")
        add(mem, "b", "Carol lives in Paris.")
        events = revision_changes(db, "u")
        assert [(e["revision"], e["event_seq"], e["op"], e["new"]["value"]) for e in events] == [
            (2, 0, "REPLACE", "paris"),
            (2, 1, "REPLACE", "paris"),
        ]
        assert {e["old"]["value"] for e in events} == {"lisbon", "madrid"}
    finally:
        mem.close()
    mem = CodingMemory(path)
    try:
        assert mem.add("a", "u", "s", messages) == 1
        add(mem, "b", "Carol lives in Paris.")
        db = mem.store.db
        assert revision_changes(db, "u") == events
        states = db.execute("SELECT decided_revision,state FROM fact_status_events").fetchall()
        assert [tuple(row) for row in states] == [(2, "revoked")] * 2
        assert [v.value for v in visible_claims(db, "u")] == ["paris"]
        assert {v.value for v in visible_claims(db, "u", known_rev=1)} == {"lisbon", "madrid"}
        for city in ("lisbon", "madrid"):
            (node,) = fact_rows(mem, city)
            assert shown(mem, node, known_rev=1) == ("disputed", "conflict")
            assert shown(mem, node) == ("withdrawn", "revoked")
    finally:
        mem.close()


@pytest.mark.parametrize("verb", ["now lives in", "moved to"])
def test_explicit_correction(verb: str) -> None:
    """同条消息内明确搬家或更新仍能替换旧值。"""
    mem = CodingMemory(":memory:")
    try:
        add(mem, "a", f"{LISBON}\nCarol {verb} Madrid.")
        db = mem.store.db
        (event,) = revision_changes(db, "u")
        assert event["reason"] == "explicit_replace"
        assert event["old"]["mid"] == event["new"]["mid"]
        assert [v.value for v in visible_claims(db, "u")] == ["madrid"]
        assert shown(mem, fact_rows(mem, "lisbon")[0]) == ("withdrawn", "revoked")
        assert shown(mem, fact_rows(mem, "madrid")[0])[0] == "supported"
    finally:
        mem.close()


def test_april_workday_only() -> None:
    """四月工作日的例外不影响周末、其他日期和旧版本。"""
    mem = CodingMemory(":memory:")
    try:
        add(mem, "a", "我喝咖啡。")
        add(mem, "b", "只在四月工作日改喝牛奶。")
        db = mem.store.db
        (event,) = revision_changes(db, "u")
        assert event["op"] == "EXCEPT"
        assert event["new"]["valid_from"] == "2026-04-01"
        assert event["new"]["valid_to"] == "2026-05-01"
        for day in ("03-31", "04-01", "04-30", "05-01"):
            for rev in (1, 2):
                for ctx in (WORK, REST):
                    rows = visible_claims(
                        db, "u", valid_at=f"2026-{day}", known_rev=rev, context=ctx
                    )
                    inside = day.startswith("04") and ctx == WORK and rev == 2
                    assert [v.value for v in rows] == ["牛奶" if inside else "咖啡"]
        broad = visible_claims(db, "u", valid_at="2026-04-01")
        assert len(broad) == 2
        assert broad[0].restricted_by == ("except_by:" + event["new"]["claim_id"],)
    finally:
        mem.close()


def test_verbatim_return_after_admission() -> None:
    """直接检验准入后的来源身份，避免把共享入口的相似度判重算作 01 逻辑。"""
    mem = CodingMemory(":memory:")
    try:
        db = mem.store.db
        for rev, text in enumerate((COFFEE, MILK, COFFEE), 1):
            msg = SourceMessage("user", text, 1773316800)
            index_claims(db, "u", f"m{rev}", f"r{rev}", rev, msg)
            assert index_claims(db, "u", f"m{rev}", f"r{rev}", rev, msg) == []
        assert [v.mid for rev in (1, 2, 3) for v in visible_claims(db, "u", known_rev=rev)] == [
            "m1",
            "m2",
            "m3",
        ]
        assert [(e["old"]["value"], e["new"]["value"]) for e in revision_changes(db, "u")] == [
            ("咖啡", "牛奶"),
            ("牛奶", "咖啡"),
        ]
    finally:
        mem.close()
