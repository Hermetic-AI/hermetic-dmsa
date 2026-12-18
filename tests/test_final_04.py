"""日期区间定向回归。核对起止日、到期空窗、交接和事项隔离。"""

from pathlib import Path

import pytest

from dmsa.memory import CodingMemory, SourceMessage
from dmsa.memory.adapters.claim_sentences import parse_claims
from dmsa.memory.coding.models import SearchPolicy
from dmsa.memory.kernel.effective_focus import decide
from dmsa.memory.kernel.support_validity import Validity, in_window, validity_window


@pytest.mark.parametrize(
    ("query", "line"),
    [
        ("南楼设备借用", "自{a}起至{b}当日结束，南楼设备借用仅限会员。"),
        ("北岸租金", "北岸租金改为3000元，{a}生效，{b}结束时到期。"),
        ("园区门禁", "园区门禁从{a}开始，到{b}当天为止。"),
        ("展厅值班", "展厅值班：{a}至{b}（含首尾）。"),
        ("Locker access", "Locker access from {a} until the end of {b} requires a badge."),
        ("Studio hours in force", "Studio hours effective {a} and expiring at the close of {b}."),
        ("Tunnel access", "Between {a} and {b} inclusive, tunnel access requires clearance."),
        ("Winter rota", "Winter rota starts on {a}, ends on {b}."),
        ("Dock fees", "Dock fees apply from {a} up to and including {b}."),
        ("Cycle hire", "Cycle hire available {a} through {b} inclusive."),
    ],
)
def test_adjacent_intervals(query: str, line: str) -> None:
    """首日和末日有效，再晚一天只能用已生效的后继条款。"""
    rows = {
        "y": line.format(a="2028-03-01", b="2028-03-04"),
        "x": line.format(a="2028-02-27", b="2028-02-29"),
    }
    assert decide(query, rows, day="2028-02-26") == ()
    assert decide(query, rows, day="2028-02-27") == ("x",)
    assert decide(query, rows, day="2028-02-29") == ("x",)
    assert decide(query, rows, day="2028-03-01") == ("y",)
    assert decide(query, rows, day="2028-03-05") == ()
    assert decide(query, {"x": rows["x"]}, day="2028-03-01") == ()


@pytest.mark.parametrize(
    ("text", "first", "last"),
    [
        ("Access from July 3 until July 7.", True, False),
        ("Access after July 3 through July 7.", False, True),
        ("Access between July 3 and July 7 exclusive.", False, False),
        ("Access from July 3 through July 7 (exclusive).", True, False),
        ("Access from July 3 until the start of July 7.", True, False),
        ("Access from July 3 until the close of business on July 7.", True, True),
    ],
)
def test_endpoint_semantics(text: str, first: bool, last: bool) -> None:
    """含末日、排除末日和双开区间不能相互覆盖。"""
    rows = {"ok": text}
    for day, allowed in (("July 3", first), ("July 4", True), ("July 7", last)):
        assert decide(f"Access on {day}", rows) == (("ok",) if allowed else ())


@pytest.mark.parametrize(
    "line",
    [
        "From March 1 the lab closed. Visits resume on March 3.",
        "The lab moved on March 1 and March 3.",
        "The lab charges EUR 2025 and EUR 2026.",
        "The lab is available from 2028-02-30 to 2028-03-31.",
    ],
)
def test_no_fake_range(line: str) -> None:
    """不能把独立事件、无效日期或两个金额拼成一个期限。"""
    assert decide("Lab hours", {"x": line}, day="2028-03-02") is None


def test_scope_and_gap() -> None:
    """同一场地的其他事项在空档中也不能替代指定事项。"""
    rows = {
        "a": "North depot loading desk effective May 1 and expiring at the end of May 5.",
        "b": "North depot repair desk effective May 6 and expiring at the end of May 8.",
        "c": "South depot loading desk effective May 6 and expiring at the end of May 8.",
    }
    assert decide("North depot loading desk in force", rows, day="2027-05-05") == ("a",)
    assert decide("North depot loading desk in force", rows, day="2027-05-06") == ()


@pytest.mark.parametrize(
    ("query", "text"),
    [
        ("临时货运站点", "临时货运站点设在东门，2028年8月1日生效，2028年8月12日当日结束。"),
        (
            "Bay workshop location in force",
            "The Bay workshop location is Pier, effective 2028-08-01 "
            "and expiring at the close of 2028-08-12.",
        ),
    ],
)
def test_sdk(tmp_path: Path, query: str, text: str) -> None:
    """真实短行交付保留完整起止时间，到期后不得退回最近一条。"""
    policy = SearchPolicy(
        scope_revision=1, support_state=1, recheck=1, evidence_sets=1, source_span=1
    )
    mem = CodingMemory(tmp_path / "test", policy=policy)
    try:
        mem.add("r", "scope", "s", [SourceMessage("user", text)])
        result = mem.search(query, "scope", 3, valid_at="2028-08-12")
        assert [h.content.partition("\n")[2] for h in result] == [text]
        assert not mem.search(query, "scope", 3, valid_at="2028-08-13")
    finally:
        mem.close()


@pytest.mark.parametrize(
    ("query", "text"),
    [
        ("货运预约", "货运预约在2030年9月4日当天结束。"),
        ("Library access", "Library access expires at the end of September 4, 2030."),
        ("Room bookings", "Room bookings valid until the close of business on 2030-09-04."),
    ],
)
def test_single_end(query: str, text: str) -> None:
    """单独标明日终失效时，口径与完整区间一致。"""
    assert decide(query, {"r": text}, day="2030-09-04") == ("r",)
    assert decide(query, {"r": text}, day="2030-09-05") == ()


def test_year_rollover() -> None:
    """跨年日期和倒置范围不得按月日折叠。"""
    line = "客房登记从2028-12-28开始至2029-01-04当日结束。"
    assert decide("客房登记", {"a": line}, day="2028-01-02") == ()
    assert decide("客房登记", {"a": line}, day="2029-01-02") == ("a",)
    assert decide("客房登记", {"a": line}, day="2029-01-05") == ()
    assert not decide("客房登记", {"a": "客房登记限2028-05-31至2028-05-01。"}, day="2028-05-21")


def test_no_event_splice() -> None:
    """不能因为出现两个日期就合并同一行中的不同事项。"""
    row = "站台清扫自2028-01-01开始，仓库盘点至2028-01-31结束。"
    assert decide("站台清扫", {"r": row}, day="2028-01-11") is None


@pytest.mark.parametrize("tag", ["（含）", "，含首尾两天", "（含截止当日）", "，包括当天"])
def test_declared_end(tag: str) -> None:
    """明确包末日时转换到下一天，未声明和明确排除仍按原半开口径。"""
    base = "施工证有效期从2028-02-01至2028-02-29"
    window = validity_window(base + tag + "。")
    assert window == Validity("2028-02-01", "2028-03-01")
    assert in_window(window, "2028-02-29")
    assert not in_window(window, "2028-03-01")
    for other in ("。", "（不含当日）。", "，含午餐。", "，不包括首尾两日。"):
        assert validity_window(base + other) == Validity("2028-02-01", "2028-02-29")


def test_only_explicit_window_attaches() -> None:
    """后置日期只限定紧邻的声明，不能越过其他事项。"""
    (claim,) = parse_claims(
        "礼堂席位用西区，2027-12-28生效，2027-12-31结束时到期。", role="user", default_year=2030
    )
    assert (claim.valid_from, claim.valid_to) == ("2027-12-28", "2028-01-01")
    assert claim.value == "西区"
    for tail in (
        "，节日活动2027-12-28生效，2027-12-31结束时到期。",
        "，2027-12-28报道，2027-12-31结束。",
        "，2027-12-28生效，2027-13-31结束时到期。",
    ):
        other = parse_claims("礼堂席位用西区" + tail, role="user", default_year=2030)[0]
        assert not other.valid_from
        assert not other.valid_to


@pytest.mark.parametrize(
    "format_string",
    [
        "巡检员为{value}，有效期从{a}至{b}，含首尾两日。",
        "巡检员用{value}，{a}生效，{b}结束时到期。",
    ],
)
def test_underlying_visibility(tmp_path: Path, format_string: str) -> None:
    """倒序写入并按有效日选择，失权与过期不得靠旧行回填。"""
    policy = SearchPolicy(
        scope_revision=1, support_state=1, recheck=1, evidence_sets=1, source_span=1
    )
    mem = CodingMemory(tmp_path / "dates", policy=policy)
    try:
        old = format_string.format(value="甲组", a="2028-02-01", b="2028-02-10")
        now = format_string.format(value="乙组", a="2028-02-11", b="2028-02-29")
        for i, line in enumerate((now, old)):
            mem.add(str(i), "u", "s", [SourceMessage("user", line)])
        q = "巡检员"
        for day, expected in (("2028-02-10", old), ("2028-02-11", now), ("2028-02-29", now)):
            hits = mem.search(q, "u", 3, valid_at=day)
            assert [h.content.partition("\n")[2] for h in hits] == [expected]
        assert not mem.search(q, "u", 3, valid_at="2028-03-01")
        assert not mem.search(q, "other", 3, valid_at="2028-02-29")
        mem.store.db.execute(
            "UPDATE memory_stats SET evicted=1 WHERE chunk_id IN "
            "(SELECT id FROM chunks WHERE text=?)",
            (now,),
        )
        mem.store.db.commit()
        assert not mem.search(q, "u", 3, valid_at="2028-02-29")
    finally:
        mem.close()
