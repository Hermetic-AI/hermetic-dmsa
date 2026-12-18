"""01 纯选择器回归，输入由调用方按已知版本与权限截断。"""

import pytest

from dmsa.memory.kernel.revision_focus import decide, wants

Q = "展会负责人是谁？"
A = "展会负责人是程姐。"
B = "展会负责人正式改为刘工。"
NEXT = "从2027年3月1日起展会负责人换为叶主任。"


@pytest.mark.parametrize(
    ("query", "old", "change"),
    [
        (Q, A, B),
        ("我的画室地点在哪里？", "画室定在三楼。", "画室地点调整至西楼。"),
        ("巡检表交给谁？", "巡检表交给仓管。", "巡检表接收人已变更为组长。"),
        ("Who is my guide?", "My guide is Al.", "My guide has changed to Jo."),
        (
            "Where is the rehearsal?",
            "The rehearsal is at Loft A.",
            "The rehearsal moved to Loft B.",
        ),
        (
            "What is our badge color?",
            "Our badge color is teal.",
            "We changed our badge color to white.",
        ),
    ],
)
def test_snapshots(query: str, old: str, change: str) -> None:
    """过滤后的单行能自证，双行依据更正词选择而非位置。"""
    assert wants(query)
    assert decide(query, {"old": old}) == ("old",)
    assert decide(query, {"new": change}) == ("new",)
    for pair in ({"old": old, "new": change}, {"new": change, "old": old}):
        assert decide(query, pair) == ("new",)


@pytest.mark.parametrize(
    "noise",
    [
        "展会负责人的电话改为一号分机。",
        "其他展会负责人已改为小刘。",
        "展会负责人助理换为小程。",
        "航班临时取消。",
        "晚会负责人换为刘工。",
    ],
)
def test_other_updates(noise: str) -> None:
    """其他主体或属性的更正不能替换原值。"""
    assert decide(Q, {"a": A, "b": noise}) == ("a",)
    assert decide(Q, {"b": noise}) is None


@pytest.mark.parametrize(
    "line",
    [
        "展会负责人是阿南。",
        "展会负责人可能改为周工。",
        "展会负责人改成小吴好吗？",
        "展会负责人任命已撤销。",
        "周末展会负责人改为小吴。",
        "展会负责人取消。",
        "展会负责人改为小吴，仅限上午。",
        "展会负责人改为小吴。\n其余不变。",
    ],
)
def test_uncertain(line: str) -> None:
    """冲突、撤销和有条件覆盖交回常规路径。"""
    assert decide(Q, {"a": A, "b": line}) is None


def test_dates() -> None:
    """有效期左闭，未来唯一证据不得提前交付。"""
    rows = {"a": A, "b": NEXT}
    assert decide(Q, rows, day="2027-02-28") == ("a",)
    assert decide(Q, rows, day="2027-03-01") == ("b",)
    assert decide(Q, {"b": NEXT}, day="2027-02-28") == ()
    assert decide(Q, rows) is None
    assert decide(Q, rows, day="2027-02-29") is None
    assert decide("2027年2月1日展会负责人是谁？", rows) == ("a",)
    assert decide("2027年2月1日展会负责人是谁？", rows, day="2027-04-01") is None


def test_multiple_changes() -> None:
    """同日或无日期的多个修订不可按写入顺序解冲突。"""
    earlier = "2027-01-02起展会负责人改为班长。"
    rows = {"b": NEXT, "a": earlier}
    assert decide(Q, rows, day="2027-02-01") == ("a",)
    assert decide(Q, rows, day="2027-04-01") == ("b",)
    assert decide(Q, {"a": B, "b": "展会负责人换为小金。"}) is None
    assert decide(Q, {"a": NEXT, "b": NEXT.replace("叶主任", "小金")}, day="2027-03-01") is None


def test_english_subject_and_time() -> None:
    """同前缀姓名不合并，明确未来生效日要截断。"""
    query = "Who is Lin's coach?"
    rows = {
        "a": "Lin's coach is Ben.",
        "b": "Lina's coach changed to Amy.",
        "c": "Lin's coach changed to Max effective 2028-10-30.",
    }
    assert decide(query, rows, day="2028-10-29") == ("a",)
    assert decide(query, rows, day="2028-10-30") == ("c",)
    assert decide(query, {"a": rows["b"]}) is None


@pytest.mark.parametrize(
    "q",
    [
        "",
        "会议记录",
        "工作日我喜欢什么？",
        "项目预算上限是多少？",
        "谁负责和谁批准？",
        "Where does Ann live?",
        "Who was revoked?",
    ],
)
def test_prefilter(q: str) -> None:
    """预筛排除陈述、多问、条件、状态与已支持的专用事实。"""
    assert not wants(q)
    assert decide(q, {"a": A}) is None


def test_size() -> None:
    """没有候选或超出约定上限时不自行截断。"""
    assert decide(Q, {}) is None
    assert decide(Q, {str(i): A for i in range(241)}) is None


@pytest.mark.parametrize(
    ("query", "before", "after"),
    [
        (
            "Who chairs the safety council?",
            "Iris chairs the safety council.",
            "The safety council appointed Quinn as its new chair.",
        ),
        (
            "What is the unit symbol?",
            "The unit symbol is a kite.",
            "The unit voted to replace its symbol with a tree.",
        ),
        (
            "Which courier delivers our documents?",
            "River Cargo delivers our documents.",
            "We switched our document courier to North Express.",
        ),
        (
            "What material did I order for the shelves?",
            "I ordered oak for the shelves.",
            "I changed my shelves material order to birch.",
        ),
        (
            "How is the deposit paid?",
            "The deposit is paid by card.",
            "The deposit payment has changed to cash.",
        ),
        (
            "Where is the trailer parked?",
            "The trailer is parked by the garage.",
            "I moved the trailer to the south lot.",
        ),
        (
            "What is my cat's call name?",
            "My cat answers to Salt.",
            "I changed my cat's call name to Pepper.",
        ),
        (
            "Which journal do I subscribe to?",
            "I subscribe to Sky Review.",
            "I switched my journal subscription to Wind Review.",
        ),
    ],
)
def test_english_voice(query: str, before: str, after: str) -> None:
    """覆盖疑问主语、被动式、宾语前置及任命和搬迁语义。"""
    assert decide(query, {"before": before}) == ("before",)
    assert decide(query, {"before": before, "after": after}) == ("after",)


@pytest.mark.parametrize(
    "text",
    [
        "Our guide changed to Sol.",
        "My guide changed.",
        "My guide was appointed.",
        "My guide was replaced.",
        "My guide is",
        "My guide now",
        "My guide has not changed.",
        "My guide is Tom until Friday.",
        "My guide changed to Wei effective 2027-02-30.",
    ],
)
def test_incomplete_english(text: str) -> None:
    """不完整或相斥断言不得被当成有效修订。"""
    assert decide("Who is my guide?", {"x": text}) is None
