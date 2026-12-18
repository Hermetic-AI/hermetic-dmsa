"""验证查询修饰、事实语序和未知冲突回退。"""

import pytest

from dmsa.memory.kernel.revision_focus import decide, wants


@pytest.mark.parametrize(
    ("q", "old", "changed", "last", "noise"),
    [
        (
            "根据选定的版本，请仅核对北部基地的休息区。",
            "请记录，北部基地休息区用前厅。",
            "北部基地重新指定休息区为后院。",
            "更正：北部基地休息区最后定为露台。",
            "北部基地休息区出口调整为南门。",
        ),
        (
            "南部校区的领队是谁？请只返回答案。",
            "南部校区决定选用黎老师作为领队。",
            "南部校区领队换成了宋老师，即刻执行。",
            "再次更正，南部校区领队最终确认为杜老师。",
            "北部校区领队最终定为小齐。",
        ),
        (
            "In the specified snapshot, show just the east office director.",
            "East Office lists Ada as its director.",
            "East Office now names Cary as its director.",
            "Latest update regarding East Office: the director is Nora.",
            "The new director for West Office is Luna.",
        ),
        (
            "Who is the regional captain in the chosen version? Provide only the answer.",
            "The captain selected by Regional is Kay.",
            "Effective now, the regional captain is Lynn.",
            "Final revision for Regional: the captain is Joan.",
            "Regional picked Robert for its deputy captain.",
        ),
    ],
)
def test_visible_prefix(q: str, old: str, changed: str, last: str, noise: str) -> None:
    """逐次扩大可见前缀，同属性异主体或相邻属性都不覆盖。"""
    assert wants(q)
    rows = {"old": old, "other": noise}
    assert decide(q, rows) == ("old",)
    rows["new"] = changed
    assert decide(q, rows) == ("new",)
    rows["last"] = last
    assert decide(q, rows) == ("last",)


@pytest.mark.parametrize(
    ("q", "line"),
    [
        ("请只查询社区活动地点。", "社区已决定更换活动地点，新位置为湖边。"),
        ("请核对西站的常用线路。", "西站常用线路是环线。"),
        ("请查车队队长。", "车队登记的队长是何工。"),
        ("查询车队队长。", "即日起，车队队长是何工。"),
        ("Find the garden logo.", "Note the rose as the garden logo."),
        ("Find the garden logo.", "For Garden, the logo is rose."),
        ("Find the garden logo.", "The new logo for Garden is rose."),
    ],
)
def test_single(q: str, line: str) -> None:
    """仅剩一行时仍可通过完整主题确认。"""
    assert decide(q, {"x": line}) == ("x",)


@pytest.mark.parametrize(
    ("q", "a", "b"),
    [
        ("查询城西网点地址。", "城西网点地址是北街。", "城西网点地址改为中心路，仅限周末。"),
        ("查询城西网点地址。", "城西网点地址是北街。", "城西网点更换地址，新电话为五号。"),
        ("查询城西网点地址。", "城西网点地址是北街。", "更正，城西网点地址暂定为中心路。"),
        ("查询城西网点地址。", "城西网点地址改为北街。", "更正，城西网点地址是中心路。"),
        ("Find the team lead.", "Team names Bo as its lead.", "Team lists Chi as its lead."),
        ("Find the team lead.", "Team lead is Bo.", "For Team, the lead is Chi, only if ready."),
        ("Find the team lead.", "Team lead is Bo.", "Correction: the team lead might be Chi."),
    ],
)
def test_no_guess(q: str, a: str, b: str) -> None:
    """不按顺序消解同级冲突，不剥离不确定语气或陌生分句。"""
    assert decide(q, {"a": a, "b": b}) is None
