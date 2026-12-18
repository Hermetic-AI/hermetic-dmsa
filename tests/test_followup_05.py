"""具名授权、转授与撤回的定向双语回归。"""

import pytest

from dmsa.memory.kernel.delegation_focus import decide, wants

CN = "在西站，林歌委托谁签收行李？"
EN = "Who did Sam permit to order supplies at White Park?"
TOP = "林歌委托许宁在西站和东站签收行李，允许转授权。"
SUB = "许宁准许陆雪在西站签收行李。"
CHAIN = "陆雪通过许宁从林歌获得在哪个站签收行李的权限？"
ROOT = (
    "Sam grants Eve permission to order supplies at White Park and New Park "
    "with authority to delegate."
)
DOWN = "Eve permits Owen to order supplies at New Park."
VIA = "Where may Owen order supplies with permission from Sam through Eve?"


@pytest.mark.parametrize(
    ("q", "line", "bad"),
    [
        (
            CN,
            "林歌授权许宁在西站签收行李。",
            [
                "林歌允许程欣在西站签收信件",
                "林歌允许余平在西站重新签收行李",
                "林歌允许程欣在西站北区签收行李",
                "林歌远委托许宁在西站签收行李",
            ],
        ),
        (
            EN,
            "Sam allowed Jo to order supplies at White Park.",
            [
                "Samson allowed Jo to order supplies at White Park",
                "Sam permits Jo to order supplies at White Park East",
                "Sam permits Jo to order red supplies at White Park",
            ],
        ),
    ],
)
def test_actor(q: str, line: str, bad: list[str]) -> None:
    """逐项核准授予人、动作、地点，不把近名视作同一实体。"""
    assert wants(q)
    rows = {str(i): item for i, item in enumerate(bad)}
    assert decide(q, rows) == ()
    assert decide(q, {"right": line, **rows}) == ("right",)


@pytest.mark.parametrize(("q", "up", "down"), [(CHAIN, TOP, SUB), (VIA, ROOT, DOWN)])
def test_chain(q: str, up: str, down: str) -> None:
    """两跳都存在且同一范围，按授权流向返回。"""
    assert decide(q, {"p": up, "c": down}) == ("p", "c")
    assert decide(q, {"p": up}) == ()
    assert decide(q, {"c": down}) == ()


@pytest.mark.parametrize(
    "up",
    [
        TOP.replace("允许", "禁止"),
        TOP.split("，")[0],
        TOP.replace("林歌", "林歌远"),
        TOP.replace("许宁", "许宁安"),
        TOP.replace("西站", "北站"),
        TOP.replace("行李", "报纸"),
    ],
)
def test_upstream(up: str) -> None:
    """有下游也不能跳过上游角色与转授条件。"""
    assert decide(CHAIN, {"a": up, "b": SUB}) == ()


@pytest.mark.parametrize(
    "down",
    [
        DOWN.replace("Owen", "Owens"),
        DOWN.replace("Eve", "Eva"),
        DOWN.replace("New Park", "Lake Park"),
        DOWN.replace("order", "sell"),
        DOWN.replace("New Park", "New Park and Zero Park"),
    ],
)
def test_downstream(down: str) -> None:
    """不得扩大上游授权。"""
    assert decide(VIA, {"a": ROOT, "b": down}) == ()


@pytest.mark.parametrize(
    ("q", "parent", "child", "withdraw"),
    [
        (VIA, ROOT, DOWN, "Sam revoked the permission for Eve to order supplies at New Park."),
        (VIA, ROOT, DOWN, "Eve withdrew permission for Owen to order supplies at New Park."),
        (CHAIN, TOP, SUB, "林歌收回给许宁在西站签收行李的许可。"),
        (CHAIN, TOP, SUB, "许宁撤销对陆雪在西站签收行李的授权。"),
    ],
)
def test_broken(q: str, parent: str, child: str, withdraw: str) -> None:
    """任一边撤回，不能继续证明正向权限。"""
    assert decide(q, {"up": parent, "down": child, "x": withdraw}) == ()


@pytest.mark.parametrize(
    ("state", "who", "grant", "withdraw", "other"),
    [
        (
            "请查询林歌对许宁在西站签收行李的授权状态。",
            CN,
            "林歌准许许宁在西站签收行李。",
            "林歌撤回了给许宁在西站签收行李的授权。",
            "林歌委托许宁在东站签收行李。",
        ),
        (
            "Show the latest decision by Sam about allowing Jo to order supplies at White Park.",
            EN,
            "Sam allows Jo to order supplies at White Park.",
            "Sam revoked permission for Jo to order supplies at White Park.",
            "Sam allows Joe to order supplies at New Park.",
        ),
    ],
)
def test_status(state: str, who: str, grant: str, withdraw: str, other: str) -> None:
    """查决定返回撤回原件，询问当前获授者不泄露旧正例。"""
    rows = {"old": grant, "stop": withdraw, "noise": other}
    assert decide(state, rows) == ("stop",)
    assert decide(who, rows) == ()
    rows["again"] = grant
    assert decide(state, rows) == ("again",)
    assert decide(who, rows) == ("again",)


@pytest.mark.parametrize(
    "q",
    [
        "指定日期我的权限是什么？",
        "我的授权何时生效？",
        "2027年3月我有什么权限？",
        "As of 2027-04-01, what are my rights?",
        "What is my authorization on the requested date?",
    ],
)
def test_dates(q: str) -> None:
    """不拦截由日期模块处理的问题。"""
    assert not wants(q, day="2027-04-01")
    assert decide(q, {"a": TOP}, day="2027-04-01") is None


def test_passive_and_revocation() -> None:
    """被动许可和所有格撤回仍关联同一授权方向。"""
    q = "Who was allowed by Jon to inspect lamps in the gallery?"
    grants = {"first": "Bo was authorized by Jon to inspect lamps in the gallery."}
    assert decide(q, grants) == ("first",)
    grants["stop"] = "Jon revoked Bo's permission to inspect lamps in the gallery."
    assert decide(q, grants) == ()


@pytest.mark.parametrize(
    ("q", "line", "denial"),
    [
        (CN, "林歌授权叶冬在西站签收行李。", "林歌不再允许叶冬在西站签收行李。"),
        (
            EN,
            "Sam permits Jo to order supplies at White Park.",
            "Sam does not allow Jo to order supplies at White Park.",
        ),
    ],
)
def test_denied(q: str, line: str, denial: str) -> None:
    """不允许的最新决定不可当作授权。"""
    assert decide(q, {"grant": line, "stop": denial}) == ()


def test_chinese_word_order() -> None:
    """场所可在前或在受托人之后，但地点和动作必须同时匹配。"""
    rows = {"x": "周敏委托柴梦在楼下领取书包。", "y": "周敏委托柴梦在楼上领取书包。"}
    assert decide("周敏委托谁在楼下领取书包？", rows) == ("x",)
    assert decide("在楼上，周敏委托谁领取书包？", rows) == ("y",)
