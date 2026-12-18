"""F 轮独立签署、继任、明确追溯与无权异议的定向反例。"""

import pytest

from dmsa.memory.kernel.delegation_focus import decide, wants

ASK = "请追溯书院大门色调。请附原始授权、转交记录及新任正式签字的决定。"
START = "书院大门色调最初授权严乐独自拍板。"
MOVE = "书院大门色调决定权已从严乐转交给安林。"
END = "接任后安林签发新决定，书院大门色调改为靛蓝。"
LOOK = "Trace the ferry emblem. Include the original mandate, handover and current signed decision."
FIRST = "Mo originally had sole authority over the ferry emblem."
PASS = "All authority over the ferry emblem has passed from Mo to Sal."
SIGNED = "On taking over, Sal signed a replacement decision for the ferry emblem selecting a kite."


@pytest.mark.parametrize(
    ("query", "draft", "final", "other"),
    [
        (
            "晨风画室。墙上要挂什么？只接受正式签字的定案。",
            "晨风画室草案还没签字，建议挂山景。",
            "晨风画室已有正式签字，挂竹林图。",
            "新晨风画室已有正式签字，挂梅花图。",
        ),
        (
            "Harbor Group. Which instrument do we buy? Only a signed decision counts.",
            "Unsigned proposal for Harbor Group to buy bells.",
            "Signed decision for Harbor Group to buy flutes.",
            "Signed decision for Harbor Group East to buy drums.",
        ),
    ],
)
def test_standalone(query: str, draft: str, final: str, other: str) -> None:
    """同名机构、未签材料不成立，多个不同决定不猜。"""
    assert wants(query)
    assert decide(query, {"d": draft, "x": other}) == ()
    assert decide(query, {"f": final, "d": draft, "x": other}) == ("f",)
    assert (
        decide(query, {"f": final, "n": final.replace("竹林", "杨柳").replace("flutes", "pianos")})
        == ()
    )


@pytest.mark.parametrize(
    ("query", "start", "move", "end"), [(ASK, START, MOVE, END), (LOOK, FIRST, PASS, SIGNED)]
)
def test_transfer(query: str, start: str, move: str, end: str) -> None:
    """必须先授予、再移交、后签字，缺任一不可交付。"""
    assert wants(query)
    rows = {"start": start, "move": move, "end": end}
    assert decide(query, rows) == tuple(rows)
    for key in rows:
        assert decide(query, {k: v for k, v in rows.items() if k != key}) == ()
    assert decide(query, {"start": start, "end": end, "move": move}) == ()
    assert decide(query, {"move": move, "start": start, "end": end}) == ()


@pytest.mark.parametrize(
    "bad",
    [
        MOVE.replace("严乐", "严乐心"),
        MOVE.replace("安林", "安林平"),
        MOVE.replace("书院", "音乐厅"),
    ],
)
def test_broken(bad: str) -> None:
    """对照交出人、接收人与事项。"""
    assert decide(ASK, {"a": START, "b": bad, "c": END}) == ()


def test_predecessor() -> None:
    """前任晚签和外人的主张不覆盖继任者。"""
    rows = {
        "a": FIRST,
        "old": "Mo signed off on rose as the ferry emblem.",
        "b": PASS,
        "wrong": SIGNED.replace("Sal", "Sally"),
        "late": SIGNED.replace("Sal", "Mo"),
    }
    assert decide(LOOK, rows) == ()
    assert decide(
        LOOK, {**rows, "ok": SIGNED, "x": "Dee insists on changing the ferry emblem."}
    ) == ("a", "b", "ok")


@pytest.mark.parametrize(
    ("query", "grant", "valid", "wrong"),
    [
        (
            "我要核对青禾社的桌布，只引授权规则和有权人签字的选择。",
            "青禾社的桌布只授权蓝雪一人拍板。",
            "蓝雪签字选定青禾社的桌布为白色。",
            "蓝雪儿签字选定青禾社的桌布为青色。",
        ),
        (
            "Check the arch design for Ice Bay. "
            "Give the authorization rule and the authorized signer's decision.",
            "Only Ryan may decide the arch design for Ice Bay.",
            "Ryan signed off on circles as the arch design for Ice Bay.",
            "Ryan selected squares for the arch design for Ice Bay.",
        ),
    ],
)
def test_owner(query: str, grant: str, valid: str, wrong: str) -> None:
    """受托人必须签字，不能只给未签意见。"""
    assert decide(query, {"a": grant, "b": wrong}) == ()
    assert decide(query, {"a": grant, "b": valid, "c": wrong}) == ("a", "b")


@pytest.mark.parametrize(
    "q",
    [
        "What is a signed integer?",
        "我想学签字，怎么练？",
        "What is the transfer fee?",
        "这张草案谁写的？",
        "Explain how a signed decision works.",
        "Who signed the attendance sheet?",
    ],
)
def test_other(q: str) -> None:
    """不接管一般知识、草案及无关签名问题。"""
    assert not wants(q)
    assert decide(q, {"a": START}) is None


def test_multi_handover() -> None:
    """多次移交需要从起点连到现任，撤销后不能继续用。"""
    q = "书院大门色调现在听谁的？请附原授权、转交记录与新任的最终签字。"
    rows = {
        "a": START,
        "b": MOVE,
        "c": END,
        "d": MOVE.replace("安林", "彭一").replace("严乐", "安林"),
        "e": END.replace("安林", "彭一").replace("靛蓝", "淡绿"),
    }
    assert decide(q, rows) == ("a", "b", "d", "e")
    assert decide(q, {**rows, "x": "书院大门色调撤销彭一的签字权。"}) == ()


def test_trace_request() -> None:
    """请求者的第一人称不等同于本人授权。"""
    q = (
        "Who has the last word on the ferry emblem? I need the initial grant of authority, "
        "transfer and successor’s signed choice."
    )
    assert decide(q, {"a": FIRST, "b": PASS, "c": SIGNED}) == ("a", "b", "c")
    assert decide(q, {"a": FIRST, "c": SIGNED.replace("Sal", "Mo")}) == ()


def test_explicit_grant() -> None:
    """单条签字原文无法代替请求中要求的授权。"""
    q = "北风工作室。采用什么纸张？只接受正式签字的定案，附原授权。"
    assert decide(q, {"a": "北风工作室已有正式签字，采用宣纸。"}) == ()
