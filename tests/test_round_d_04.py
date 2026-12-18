"""首末日、价格交接与期限省写的独立回归。"""

from dataclasses import replace
from pathlib import Path

import pytest

from dmsa.memory import CodingMemory, SourceMessage
from dmsa.memory.coding.models import SearchPolicy
from dmsa.memory.kernel.effective_focus import decide


@pytest.mark.parametrize(
    ("query", "clause"),
    [
        ("车位月租", "车位月租为八十元。首个有效日：2032-02-29。"),
        ("车位月租", "车位月租为八十元，第一天生效日期为2032年2月29日。"),
        ("车位月租", "车位月租为八十元，2032年2月29日当日开始执行。"),
        ("车位月租", "车位月租为八十元，2032年2月29日零时起算。"),
        ("车位月租", "车位月租为八十元，2032-02-29为首个适用日。"),
        ("Garage pass", "Garage pass is $39. First valid day: 29 February 2032."),
        ("Garage pass", "Garage pass is $39. First day of validity is Feb 29, 2032."),
        ("Garage pass", "Garage pass is $39 starting at midnight on 2032-02-29."),
        ("Garage pass", "Garage pass is $39 beginning at 00:00 on 2032-02-29."),
        ("Garage pass", "Garage pass is $39; 2032-02-29 is the first effective day."),
    ],
)
def test_first(query: str, clause: str) -> None:
    """只从首日起返回整句，不早一天。"""
    rows = {"p": clause}
    assert decide(query, rows, day="2032-02-28") == ()
    assert decide(query, rows, day="2032-02-29") == ("p",)
    assert decide(query, rows, day="2032-03-01") == ("p",)


@pytest.mark.parametrize(
    ("query", "clause"),
    [
        ("索道票价", "索道票价九元。最后有效日是2032年2月29日。"),
        ("索道票价", "索道票价九元，最后一个适用日为2032-02-29。"),
        ("索道票价", "索道票价九元，2032-02-29是最后一天有效。"),
        ("索道票价", "索道票价九元，2032-02-29当日结束后失效。"),
        ("索道票价", "索道票价九元，执行到2032-02-29（包括当天）。"),
        ("Lift fare", "Lift fare €42. Last valid day is 29 February 2032."),
        ("Lift fare", "Lift fare €42. Final day of validity: Feb 29, 2032."),
        ("Lift fare", "Lift fare €42 expires after the full day of 2032-02-29."),
        ("Lift fare", "Lift fare €42 ends at close of business on 2032-02-29."),
        ("Lift fare", "Lift fare €42; 2032-02-29 is the last day of validity."),
    ],
)
def test_last(query: str, clause: str) -> None:
    """声明末日时保留当天，次日没有后继条款就留空。"""
    rows = {"p": clause}
    assert decide(query, rows, day="2032-02-28") == ("p",)
    assert decide(query, rows, day="2032-02-29") == ("p",)
    assert decide(query, rows, day="2032-03-01") == ()


@pytest.mark.parametrize(
    ("query", "text"),
    [
        ("停车券", "停车券有效期为2032年2月25日至29日。"),
        ("停车券", "停车券在2032年2月25日至2月29日有效。"),
        ("停车券", "停车券在2032年2月25至29日可用。"),
        ("Parking pass", "Parking pass valid February 25–29, 2032."),
        ("Parking pass", "Parking pass valid 25 to 29 February 2032."),
        ("Parking pass", "Parking pass valid from Feb 25 through Feb 29, 2032."),
    ],
)
def test_abbreviated_range(query: str, text: str) -> None:
    """明确共用的年、月仅在同一连续区间内适用。"""
    rows = {"p": text}
    for when in ["2032-02-24", "2032-03-01", "2036-02-26"]:
        assert decide(query, rows, day=when) == ()
    for when in ["2032-02-25", "2032-02-26", "2032-02-29"]:
        assert decide(query, rows, day=when) == ("p",)


@pytest.mark.parametrize("reverse", [True, False])
@pytest.mark.parametrize(
    ("query", "old", "new"),
    [
        (
            "陶艺室的烧制费",
            "陶艺室的烧制费每件31元，最后有效日为2032-02-28。",
            "陶艺室的烧制费每件45元，2032-03-01当天起执行，试制除外。",
        ),
        (
            "Kiln charge at Reed Hall",
            "Kiln charge at Reed Hall is €31, ending after the full day of 2032-02-28.",
            "Kiln charge at Reed Hall is €45, first valid day is 2032-03-01, except trials.",
        ),
    ],
)
def test_price_transfer(tmp_path: Path, reverse: bool, query: str, old: str, new: str) -> None:
    """真实写入和查询核对倒序、空窗、完整限定、跨用户及预算不足。"""
    policy = SearchPolicy(
        scope_revision=1, support_state=1, recheck=1, evidence_sets=1, source_span=1
    )
    mem = CodingMemory(tmp_path / "prices", policy=policy)
    rows = {"a": old, "b": new}
    if reverse:
        rows = dict(reversed(rows.items()))
    try:
        for key, text in rows.items():
            mem.add(key, "u", "s", [SourceMessage("user", text)])
        for when, result in [("2032-02-28", ("a",)), ("2032-02-29", ()), ("2032-03-01", ("b",))]:
            assert decide(query, rows, day=when) == result
            hits = mem.search(query, "u", 1, valid_at=when)
            assert [h.content.partition("\n")[2] for h in hits] == [rows[k] for k in result]
        assert not mem.search(query, "v", 1, valid_at="2032-03-01")
        assert not mem.search(
            query, "u", 1, valid_at="2032-03-01", policy=replace(policy, max_tokens=1)
        )
    finally:
        mem.close()


@pytest.mark.parametrize(
    "other",
    [
        "展柜租金为400元，2030-05-01起生效。",
        "展柜租金为400元，最后有效日为2030-05-05。",
    ],
)
def test_conflict(other: str) -> None:
    """同一明确日期已有两种适用报价时阻止回填。"""
    rows = {"x": "展柜租金为300元，首个有效日为2030-05-01。", "y": other}
    assert decide("展柜租金", rows, day="2030-05-02") == ()
    assert decide("展柜租金", dict(reversed(rows.items())), day="2030-05-02") == ()


def test_open_edges() -> None:
    """起始日零时已终止，不能当作当天结束。"""
    assert decide("寄件费", {"r": "寄件费为八元，2030-04-01零时起失效。"}, day="2030-04-01") == ()
    assert (
        decide(
            "Parcel tariff",
            {"r": "Parcel tariff ends at the start of April 1, 2030."},
            day="2030-04-01",
        )
        == ()
    )
    assert (
        decide(
            "Parcel tariff",
            {"r": "Parcel tariff until April 1, 2030 excluding that day."},
            day="2030-04-01",
        )
        == ()
    )


def test_no_implicit_rule() -> None:
    """单次事件、无关分句和不合法日期均不能变成长期定价。"""
    for line in [
        "门票于2031-02-28当天售出。",
        "门票为20元。报销单最后有效日为2031-02-28。",
        "门票最后有效日为2031-02-29。",
        "门票首个有效日尚未确定，会议定于2031-02-28。",
    ]:
        assert decide("门票", {"x": line}, day="2031-02-28") is None
    assert (
        decide(
            "Ticket charge",
            {"x": "Ticket charge paid at midnight on 2031-02-28."},
            day="2031-02-28",
        )
        is None
    )


@pytest.mark.parametrize(
    ("query", "left", "right"),
    [
        (
            "Cabin charge",
            "Cabin charge at West Point is £5 from 2030-01-01.",
            "Cabin charge at West Bank is £9 from 2030-01-02.",
        ),
        ("保管费", "商店的保管费为十元，自2030-01-01起。", "饭店的保管费为五元，自2030-01-02起。"),
    ],
)
def test_no_scope_guess(query: str, left: str, right: str) -> None:
    """省略场所时，不可按较新生效日跨场所选取。"""
    assert decide(query, {"x": left, "y": right}, day="2030-01-03") == ()


@pytest.mark.parametrize(
    ("query", "row"),
    [
        ("Cabin charge at West Point", "Cabin charge at West Bank is £9 from 2030-01-02."),
        ("商店的保管费", "饭店的保管费为五元，自2030-01-02起。"),
        ("饭店的停车费", "饭店的保管费为五元，自2030-01-02起。"),
    ],
)
def test_wrong_scope(query: str, row: str) -> None:
    """其他场所、其他费用不能填补缺失答案。"""
    assert decide(query, {"x": row}, day="2030-01-03") == ()


def test_different_date_wording() -> None:
    """询问当天不能让含有当天字样的过期行优先于新价格。"""
    rows = {
        "x": "Cabin charge at North Hill is €34, last valid day is 2032-02-28.",
        "y": "Cabin charge at North Hill is €46 starting on March 1, 2032.",
    }
    assert decide("Cabin charge at North Hill on that day", rows, day="2032-03-01") == ("y",)


def test_invalid_omission() -> None:
    """省略年时不把跨年倒序或错误日期套入申请年份。"""
    for text in ("停车券2031年2月25日至29日有效。", "停车券2031年12月31日至1月2日有效。"):
        assert decide("停车券", {"x": text}, day="2032-01-02") is None
    row = "Boat permit valid from February 27 through 3 March 2032."
    assert decide("Boat permit", {"x": row}, day="2032-03-02") == ("x",)
