"""合成双原件请求，覆盖缺口、相邻事项、撤销与冲突。"""

from types import MappingProxyType

import pytest

from dmsa.memory.kernel.quote_focus import decide, wants
from dmsa.memory.kernel.verbatim_intent import clean_query

_CN = "黄石小屋。怎样申请钥匙？通知和补充规定一起提供，保留条件。"
_EN = "Amber Wharf. Please give the bulletin and its supplement with all conditions."
_PAIR = "向阳开幕式。日期和地点是什么？请一并交齐两份确认。"
_JOINT = "The Plum concert. What are the venue and the conductor? I need both confirmations."

_CN_MAIN = "黄石小屋通知：钥匙在门卫领取，仅凭本人证件。"
_CN_EXTRA = "黄石小屋补充规定，归还至柜台；须于下午六点前。"
_EN_MAIN = "Amber Wharf bulletin. Hire skates at reception; members only."
_EN_EXTRA = "Amber Wharf supplement: Return them upstairs; by five."
_DATE = "向阳开幕式，日期确定为五月三日。"
_ROOM = "向阳开幕式另有确认，地点是东大厅。"
_VENUE = "For the Plum concert the venue is Blossom Square."
_MUSIC = "The conductor for the Plum concert is confirmed as Noah."


@pytest.mark.parametrize(
    ("query", "first", "second"),
    [
        (_CN, _CN_MAIN, _CN_EXTRA),
        (_EN, _EN_MAIN, _EN_EXTRA),
        (_PAIR, _DATE, _ROOM),
        (_JOINT, _VENUE, _MUSIC),
        ("关于向阳开幕式：哪天在哪儿举行？两项确认缺一不可。", _DATE, _ROOM),
        (
            "For the Plum concert: Who leads us and where? Give the two confirmations together.",
            _VENUE,
            _MUSIC,
        ),
        ("黄石小屋：补充规定与通知都要。", _CN_MAIN, _CN_EXTRA),
        ("Amber Wharf. Send the bulletin plus the supplement.", _EN_MAIN, _EN_EXTRA),
        (
            "桔山工社。公告与补充条款都需引用。",
            "桔山工社公告，领取木牌。",
            "桔山工社补充条款，离场时归还。",
        ),
        (
            "Apricot Lane. Provide both the notice and the addendum.",
            "Apricot Lane notice. Queue here.",
            "Apricot Lane addendum. Doors shut at noon.",
        ),
    ],
)
def test_pair(query: str, first: str, second: str) -> None:
    """完整组不依赖写入先后，缺任一项均为空。"""
    assert wants(query)
    for rows in ({"x": first, "y": second}, {"y": second, "x": first}):
        items = MappingProxyType(rows)
        result = decide(query, items)
        assert result is not None
        assert len(result) == 2
        assert set(result) == {"x", "y"}
        assert {items[k] for k in result} == {first, second}
        assert decide(query, {**rows, "dup": second}) == ()
    for sparse in ({}, {"x": first}, {"y": second}):
        assert decide(query, sparse) == ()


@pytest.mark.parametrize(
    ("query", "first", "bad"),
    [
        (_CN, _CN_MAIN, "黄石小屋东区补充规定，须于当天归还。"),
        (_CN, _CN_MAIN, "老黄石小屋补充规定，须于当天归还。"),
        (_CN, _CN_MAIN, "黄石小屋补充规定，明日归还。"),
        (_EN, _EN_MAIN, "Amber Wharfs supplement. Must return in person."),
        (_EN, _EN_MAIN, "Amber Wharf supplement. Return downstairs."),
        (_PAIR, _DATE, "向阳开幕式另有确认，日期是七月三日。"),
        (_PAIR, _DATE, "向阳开幕式另有确认，价格是两百元。"),
        (_PAIR, _DATE, "向阳开幕式另有确认，地点待定。"),
        (_JOINT, _VENUE, "The conductor for the Plum concert rehearsal is confirmed as Ken."),
        (_JOINT, _VENUE, "The venue for the Plum concert is confirmed as Cedar Square."),
        (_JOINT, _VENUE, "The director for the Plum concert is confirmed as Pat."),
        (_JOINT, _VENUE, "The conductor for the Plum concert is not confirmed."),
    ],
)
def test_wrong_pair(query: str, first: str, bad: str) -> None:
    """近名、缺条件、同字段重复或不同确认项均不能补位。"""
    assert decide(query, {"a": first, "b": bad}) == ()


@pytest.mark.parametrize(
    ("query", "first", "second", "block"),
    [
        (_CN, _CN_MAIN, _CN_EXTRA, "黄石小屋补充规定已撤回。"),
        (_EN, _EN_MAIN, _EN_EXTRA, "Amber Wharf bulletin was withdrawn."),
        (_PAIR, _DATE, _ROOM, "向阳开幕式取消，原有确认均作废。"),
        (_JOINT, _VENUE, _MUSIC, "The conductor for the Plum concert was replaced."),
        (_JOINT, _VENUE, _MUSIC, "The conductor for the Plum concert is confirmed as Vera."),
    ],
)
def test_conflict(query: str, first: str, second: str, block: str) -> None:
    """冲突和撤销不能靠排序解决。"""
    assert decide(query, {"a": first, "b": second, "c": block}) == ()
    assert decide(query, {"c": block, "a": first, "b": second}) == ()


@pytest.mark.parametrize(
    "query",
    [
        "黄石小屋。只要通知，不要补充规定。",
        "Amber Wharf. Give either the notice or the supplement.",
        "What time is it?",
        "Provide both confirmations together.",
        "Amber Wharf. The bulletin and the supplement are optional.",
    ],
)
def test_not_pair(query: str) -> None:
    """未知主体或可选请求不接管。"""
    assert not wants(query)
    assert decide(query, {}) is None


def test_cleaned_business_request() -> None:
    """上游仅去掉交付后缀，约束和原件要求仍在。"""
    request = clean_query(_PAIR + "请逐条照录全部消息的全文。缺证就留空。")
    assert request == _PAIR
    assert decide(request, {"a": _DATE, "b": _ROOM}) == ("a", "b")
    assert decide(request, {"a": _DATE, "b": _ROOM}, day="2030-01-01") is None


def test_negative_limitation() -> None:
    """对某类人无效的条文仍是有效限制，而整份公告失效时拒绝交付。"""
    rows = {"n": _EN_MAIN, "s": "Amber Wharf supplement. Present a pass; not valid for visitors."}
    assert decide(_EN, rows) == ("n", "s")
    assert decide(_EN, {**rows, "r": "The Amber Wharf supplement is not valid."}) == ()
