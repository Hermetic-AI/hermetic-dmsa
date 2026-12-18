"""生效与到期选择的独立回归，使用自造条款核对真实完整行。"""

from pathlib import Path

import pytest

from dmsa.memory import CodingMemory, SourceMessage
from dmsa.memory.coding.models import SearchPolicy
from dmsa.memory.kernel.effective_focus import decide, wants


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize(
    ("label", "start"),
    [
        ("生效日期：", "2028年3月1日"),
        ("启用日为", "二〇二八年三月一日"),
        ("生效日是", "2028-03-01"),
        ("自", "2028/03/01起"),
    ],
)
def test_start(reverse: bool, label: str, start: str) -> None:
    """后置生效日和前置生效日按同一业务日比较。"""
    rows = {
        "old": "自2027年12月2日起，本季巡检站点为河湾。",
        "new": f"本季巡检站点变更为北岸，{label}{start}。",
        "other": "下季巡检站点变更为松岗，自2028-03-04起。",
    }
    if reverse:
        rows = dict(reversed(rows.items()))
    assert decide("本季巡检站点", rows, day="2028-02-29") == ("old",)
    assert decide("本季巡检站点", rows, day="2028-03-01") == ("new",)
    assert decide("2028年3月5日本季巡检站点是什么？", rows) == ("new",)


@pytest.mark.parametrize(
    "end", ["有效至2028年2月29日（含当天）", "截止日期为2028-02-29", "授权到期日：2028-02-29"]
)
@pytest.mark.parametrize("reverse", [False, True])
def test_transfer(end: str, reverse: bool) -> None:
    """同授权人不同对象、同对象不同授权人都不能借用。"""
    rows = {
        "a": f"岚山授权岳明核验仓单，{end}。",
        "b": "自2028-03-01起由柏林接任，获岚山授权核验仓单。",
        "c": "岚山授权文华核验船票，有效至2028-03-05。",
        "d": "齐山授权海宁核验仓单，有效至2028-03-06。",
    }
    if reverse:
        rows = dict(reversed(rows.items()))
    q = "谁获岚山授权核验仓单？"
    assert wants(q, day="2028-02-29")
    assert decide(q, rows, day="2028-02-29") == ("a",)
    assert decide("2028年3月1日" + q, rows) == ("b",)
    assert decide(q, {k: v for k, v in rows.items() if k != "b"}, day="2028-03-01") == ()


@pytest.mark.parametrize("end", ["through", "until", "up to and including"])
def test_en_handover(end: str) -> None:
    """英文明确含当日，接任动作不能令其他代理业务获得同等资格。"""
    rows = {
        "x": f"Alex authorizes June to inspect crates {end} February 29, 2028 inclusive.",
        "y": "Effective on March 1, 2028, Alex authorizes Miles to take over and inspect crates.",
        "z": "Alex authorizes Stan to inspect pallets through March 3, 2028.",
        "w": "Lee authorizes Blair to inspect crates through March 3, 2028.",
    }
    q = "Who may inspect crates for Alex?"
    assert decide(q, rows, day="2028-02-29") == ("x",)
    assert decide(q, rows, day="2028-03-01") == ("y",)
    assert decide(q, {"x": rows["x"], "z": rows["z"], "w": rows["w"]}, day="2028-03-01") == ()


@pytest.mark.parametrize(
    ("q", "old", "new"),
    [
        (
            "本期排班负责人",
            "2026-09-20起，本期排班负责人为程园。",
            "本期排班负责人改为韩茵，生效日为2026-10-01。",
        ),
        (
            "Which depot applies this term?",
            "This term's depot is Ridge as of 2026-09-20.",
            "This term's depot is Quarry. Effective date: 2026-10-01.",
        ),
        (
            "Who can audit invoices for Iris?",
            "Iris authorizes Tim to audit invoices through 2026-09-30.",
            "On 1 October 2026, Iris authorizes Gia to take over and audit invoices.",
        ),
    ],
)
def test_actual_search(tmp_path: Path, q: str, old: str, new: str) -> None:
    """SDK 使用真实写入和检索，必须只交付当日正确原文。"""
    policy = SearchPolicy(
        scope_revision=1, support_state=1, recheck=1, evidence_sets=1, source_span=1
    )
    mem = CodingMemory(tmp_path / "db", policy=policy)
    try:
        for i, text in enumerate((new, old)):
            mem.add(str(i), "owner", "s", [SourceMessage("user", text)])
        for day, expected in [("2026-09-30", old), ("2026-10-01", new)]:
            rows = {"a": old, "b": new}
            assert decide(q, rows, day=day) == (("a",) if expected == old else ("b",))
            hits = mem.search(q, "owner", 4, valid_at=day)
            assert [hit.content.partition("\n")[2] for hit in hits] == [expected]
    finally:
        mem.close()


def test_explicit_exclusion() -> None:
    """明确不含当天时，到期与接任间的空档不得用旧人填充。"""
    rows = {
        "old": "库房值守由杨丹负责，有效至2028-03-01（不含当日）。",
        "later": "自2028-03-02起库房值守由袁珂接替。",
    }
    assert decide("库房值守", rows, day="2028-02-29") == ("old",)
    assert decide("库房值守", rows, day="2028-03-01") == ()
    assert decide("库房值守", rows, day="2028-03-02") == ("later",)


def test_foreign_assignment() -> None:
    """只有旁支授权时不得选错对象。"""
    rows = {
        "a": "Vera authorizes Ian to seal parcels through 2029-02-01.",
        "b": "Ari authorizes Deb to seal doors through 2029-02-01.",
    }
    assert not decide("Who may seal doors for Vera?", rows, day="2029-01-23")
    assert not decide(
        "谁获江舟授权寄送文件？",
        {"x": "江舟授权成海寄送物资，有效至2029-02-01。"},
        day="2029-01-23",
    )


def test_term_and_amount() -> None:
    """不能用下一期同名条款，也不从四位金额生成起止日。"""
    rows = {
        "a": "This term's studio lead is Gale from 2027-06-01.",
        "b": "Next term's studio lead is Lane from 2027-06-02.",
    }
    assert decide("Studio lead this term?", rows, day="2027-06-03") == ("a",)
    assert not wants("Renewal fee EUR 2028")
    assert decide("续费金额", {"a": "续费金额为2028元。"}, day="2027-08-01") is None


@pytest.mark.parametrize(
    ("query", "wrong"),
    [
        (
            "Who may seal doors for Vera?",
            "Bob is authorized by Ari to seal doors through October 1.",
        ),
        ("Who may seal doors for Vera?", "Stan may seal parcels for Vera until May 1 inclusive."),
        ("江舟授权谁寄送文件？", "金石授权华云寄送文件，有效至2029-06-02。"),
        ("当日谁可以核对证件？", "自2029-01-01起小何可以核对申请材料。"),
        ("本期插花课程教师", "本期舞蹈课程教师由雅丽担任，自2029-01-01起。"),
        ("Studio manager this term?", "This term's garden manager is Eve as of 2029-01-01."),
    ],
)
def test_no_substitute(query: str, wrong: str) -> None:
    """只剩其他标的、其他授权方时不把它们视为合法交接。"""
    assert decide(query, {"m": wrong}, day="2029-02-01") == ()


def test_passive_transfer() -> None:
    """授权被动语态和接替动名词保持同一个委托人和事项。"""
    rows = {
        "x": "Sol is authorized by Vera to seal doors through December 31, 2028.",
        "y": "Bob takes over sealing doors for Vera on 2029-01-01.",
        "z": "Bob takes over sealing doors for Ley on 2029-01-01.",
    }
    query = "Who may seal doors for Vera?"
    assert decide(query, rows, day="2028-12-31") == ("x",)
    assert decide(query, rows, day="2029-01-01") == ("y",)


def test_range_exclusion() -> None:
    """日期区间右端的明示排除高于默认闭区间。"""
    rows = {
        "v": "Valid from 2028-05-01 through 2028-05-31 (exclusive), vault visits require an escort."
    }
    assert decide("Vault visits", rows, day="2028-05-30") == ("v",)
    assert decide("Vault visits", rows, day="2028-05-31") == ()


def test_bare_date_is_not_transfer() -> None:
    """单次办理的日期不可外推为长期授权。"""
    assert (
        decide(
            "Who may seal doors for Vera?",
            {"a": "Vera authorizes Bob to seal doors on 2028-07-01."},
            day="2028-07-02",
        )
        is None
    )


def test_explicit_english_date() -> None:
    """日期说明在行末独立成句时，只修饰紧邻条款。"""
    rows = {"p": "The bench color is sage. Start date: 2029-04-07."}
    assert decide("Bench color on 2029-04-06?", rows) == ()
    assert decide("Bench color on 2029-04-07?", rows) == ("p",)
