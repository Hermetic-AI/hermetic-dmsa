"""分区冲突、目标撤销与旁路回退。只使用合成短原件。"""

from contextlib import closing
from pathlib import Path

import pytest

from dmsa.memory import CodingMemory, SearchPolicy
from dmsa.memory.kernel import section_focus
from tests.support_state_support import add, bodies, client, http_add, http_find

ZH = "云溪工坊南区的展板颜色是什么？只找南区这边的原文。"
SOUTH = "云溪工坊南区的展板颜色是青绿。"
NORTH = "云溪工坊北区的展板颜色是浅黄。"
EN = "What is the lamp color for the atrium at Silver Hall? Quote that section only."
FIRST = "At Silver Hall, the lamp color for the atrium is blue."
OTHER = "At Silver Hall, the lamp color for the lobby is white."
GROUP = "Find the kit price at Sky School for tutors."
RIGHT = "Sky School chose 43 dollars as the kit price (only for tutors)."
WRONG = "Sky School chose 54 dollars as the kit price (only for students)."


@pytest.mark.parametrize(
    ("query", "rows", "expected"),
    [
        (ZH, [SOUTH, NORTH, "撤销云溪工坊北区的展板颜色。"], SOUTH),
        (ZH, [SOUTH, NORTH, "云溪工坊南区的展板颜色已撤回。"], ""),
        (ZH, [SOUTH, NORTH, "展板颜色已取消。"], ""),
        (ZH, [NORTH], ""),
        (ZH, [SOUTH, NORTH, "云溪工坊南区的展板颜色是紫色。"], ""),
        (ZH, [SOUTH, NORTH, "云溪工坊南区已撤销。"], ""),
        (ZH, [SOUTH, "云溪工坊北区的展板颜色是浅黄，南区是紫色。"], ""),
        (EN, [FIRST, OTHER, "The lamp color for the lobby at Silver Hall was canceled."], FIRST),
        (EN, [FIRST, OTHER, "The lamp color for the atrium at Silver Hall was canceled."], ""),
        (EN, [FIRST, OTHER, "Cancel the lamp color."], ""),
        (EN, [FIRST, OTHER, "Cancel the lamp color for the atrium."], ""),
        (EN, [FIRST, OTHER, "Cancel all lamp colors at Silver Hall."], ""),
        (EN, [OTHER], ""),
        (EN, [FIRST.replace("Silver Hall", "Gold Hall")], ""),
        (EN, [FIRST.replace("blue.", "blue, the lobby is white."), OTHER], ""),
        (GROUP, [RIGHT, WRONG], RIGHT),
        (GROUP, [WRONG], ""),
        (GROUP, [RIGHT, WRONG, "The kit price for tutors at Sky School was withdrawn."], ""),
        (GROUP, [RIGHT, WRONG, "Sky School changed the kit price for tutors."], ""),
        (GROUP, [RIGHT.replace("43 dollars", "43 dollars, 54 for students"), WRONG], ""),
        ("请查云溪工坊给学员定的展板颜色。", ["云溪工坊的展板颜色是浅黄，仅限教师。"], ""),
    ],
)
def test_section(query: str, rows: list[str], expected: str) -> None:
    """正反顺序都核对。缺少目标或撤回对象不明确时必须拒绝，不能放行到普通排序。"""
    for seq in (rows, list(reversed(rows))):
        items = {str(i): text for i, text in enumerate(seq)}
        decision = section_focus.decide(query, items)
        assert decision is not None
        assert [items[k] for k in decision] == ([expected] if expected else [])


@pytest.mark.parametrize(("check", "sets"), [(1, 0), (0, 1)])
@pytest.mark.parametrize(
    ("query", "target", "neighbor", "withdrawal"),
    [
        (ZH, SOUTH, NORTH, "云溪工坊南区的展板颜色已撤销。"),
        (EN, FIRST, OTHER, "Cancel the lamp color for the atrium at Silver Hall."),
        (GROUP, RIGHT, WRONG, "Sky School withdrew the kit price for tutors."),
    ],
)
def test_http_section(
    tmp_path: Path, query: str, target: str, neighbor: str, withdrawal: str, check: int, sets: int
) -> None:
    """经双接口验证邻区不可替代当前分区，撤销前后和历史坐标分开。"""
    policy = SearchPolicy(scope_revision=1, support_state=1, recheck=check, evidence_sets=sets)
    with closing(CodingMemory(tmp_path / "db", policy=policy)) as mem, client(mem) as http:
        http_add(http, "a", neighbor)
        http_add(http, "foreign", target, user="v")
        assert not http_find(http, query)
        http_add(http, "b", target)
        assert http_find(http, query) == [target]
        http_add(http, "c", withdrawal)
        assert not http_find(http, query)
        assert http_find(http, query, known_at_revision=2) == [target]


@pytest.mark.parametrize(
    "query",
    [
        "云溪工坊的门票价格是多少？",
        EN + " First edition only.",
        EN + " Only for children.",
        ZH + " 仅限儿童。",
        ZH + " 没有签字请留空。",
        "What was selected for the label at Pine Mill? Quote the mandate.",
        "What is the lamp color for the atrium at Silver Hall? Include the date clause.",
    ],
)
def test_more_conditions(query: str) -> None:
    """附带额外条件的请求不允许裸分区规则抢先做决定。"""
    assert not section_focus.wants(query)
    assert not section_focus.wants(EN, day="2032-01-01")


@pytest.mark.parametrize(("check", "sets"), [(1, 0), (0, 1)])
def test_section_window(tmp_path: Path, check: int, sets: int) -> None:
    """分区超过读取窗口，无法证明没有撤销或其他取值时不能降级为一次普通检索。"""
    policy = SearchPolicy(
        scope_revision=1, support_state=1, recheck=check, evidence_sets=sets, candidate_limit=1
    )
    with closing(CodingMemory(tmp_path / "window", policy=policy)) as mem, client(mem) as http:
        http_add(http, "target", RIGHT)
        assert http_find(http, GROUP) == [RIGHT]
        http_add(http, "neighbor", WRONG)
        assert not http_find(http, GROUP)
        assert http_find(http, GROUP, known_at_revision=1) == [RIGHT]


# 沿用协调方临时回归的输入和断言，集中在 02 专属入口维护。
_CURRENT = "青杉剧社西厅的当前展品是什么？只查西厅原文。"
_WEST = "青杉剧社西厅的当前展品是纸鸢。"
_EAST = "青杉剧社东厅的当前展品是风车。"
_REVOKED = "青杉剧社东厅的展品安排已取消。"


@pytest.mark.parametrize(
    ("query", "rows", "expected"),
    [
        (
            "请找青杉剧社给正席定的手环颜色，并保留范围限制，其他组别不用。",
            {
                "a": "青杉剧社的手环颜色定为朱砂，仅限正席。",
                "b": "青杉剧社的手环颜色定为雾蓝，仅限旁听席。",
            },
            ("a",),
        ),
        (
            "Find the badge material at Cedar Fair for vendors. Keep the restriction.",
            {
                "a": "Cedar Fair chose felt as the badge material (only for vendors).",
                "b": "Cedar Fair chose bamboo as the badge material (only for visitors).",
            },
            ("a",),
        ),
        (_CURRENT, {"a": _WEST, "b": _EAST, "c": _REVOKED}, ("a",)),
        (_CURRENT, {"a": _WEST, "b": "青杉剧社西厅的展品安排已取消。"}, ()),
        (_CURRENT, {"a": _EAST}, ()),
        (_CURRENT, {"a": _WEST, "b": "青杉剧社西厅的当前展品是木马。"}, ()),
    ],
)
def test_current_field(query: str, rows: dict[str, str], expected: tuple[str, ...]) -> None:
    """当前仅修饰所问字段，撤回通知中省略当前仍需核实分区。"""
    assert section_focus.wants(query)
    assert section_focus.decide(query, rows) == expected


def test_no_section() -> None:
    """仅有机构和事项不能断定用户要查其中一个分区。"""
    query = "青杉剧社的展品是什么？"
    assert not section_focus.wants(query)
    assert section_focus.decide(query, {"a": "青杉剧社西厅的展品是纸鸢。"}) is None


@pytest.mark.parametrize(
    "policy",
    [
        SearchPolicy(scope_revision=1, support_state=1),
        SearchPolicy(scope_revision=1, support_state=1, recheck=1, evidence_sets=1, source_span=1),
    ],
)
def test_local_cancellation(tmp_path: Path, policy: SearchPolicy) -> None:
    """内部检索也只能交付当前分区原文，邻区撤销不能撤回本区原文。"""
    with closing(CodingMemory(tmp_path / "scope", policy=policy)) as mem:
        add(mem, "west", _WEST)
        add(mem, "east", _EAST)
        add(mem, "void", _REVOKED)
        assert bodies(mem.search(_CURRENT, "u", 4)) == [_WEST]
