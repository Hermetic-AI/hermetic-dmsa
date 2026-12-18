"""独家决定、移交连续性及正式签署的独立回归。"""

import pytest

from dmsa.memory.kernel.delegation_focus import decide, wants

CN = "请查竹林展台的边框。给出签名规则与正式签字的定案。"
AUTH = "竹林展台的边框，唯一签批人是江苑。"
OK = "江苑已签字确认，竹林展台的边框选用黑檀。"
EN = "Find the score for the winter gala. Include the signature and the signed choice."
APPROVER = "Tess is the sole signatory for the score for the winter gala."
FINAL = "Tess signed off on Winds for the score for the winter gala."
ASSIGN = "Which submission governs the press logo under this term's assignment?"
ORIGINAL = "Initially Roy alone decided on the press logo."
MOVE = "This term for the press logo, Roy transferred signing rights to Jo."
NEW = "Jo submits sun for the press logo."
OLD = "Roy submits river for the press logo."


@pytest.mark.parametrize(
    ("q", "rule", "final", "bad"),
    [
        (
            CN,
            AUTH,
            OK,
            [
                "江苑秋已签字确认，竹林展台的边框选用黄铜。",
                "江苑填写的竹林展台的边框是合金。",
                "江苑已签字确认，竹林展台的边框选用草案中的白色。",
                "江苑签字确认，南竹林展台的边框选用亮银。",
            ],
        ),
        (
            EN,
            APPROVER,
            FINAL,
            [
                "Tessa signed off on Fire for the score for the winter gala.",
                "Tess submitted Oak for the score for the winter gala.",
                "Tess signed the draft for the score for the winter gala.",
                "Tess signed off on Sand for the score for the winter gala rehearsal.",
            ],
        ),
    ],
)
def test_signature(q: str, rule: str, final: str, bad: list[str]) -> None:
    """一字之差、草案、未签或缺规则均不得补链。"""
    assert wants(q)
    noise = {str(i): x for i, x in enumerate(bad)}
    assert decide(q, noise) == ()
    assert decide(q, {"r": rule, **noise}) == ()
    assert decide(q, {"f": final, **noise}) == ()
    assert decide(q, {"r": rule, "f": final, **noise}) == ("r", "f")
    assert decide(q, {"r": rule, "f": final, "copy": final}) == ("r", "f")


@pytest.mark.parametrize("after", [True, False])
def test_successor(after: bool) -> None:
    """移交后前任意见无论早晚均不生效。"""
    opinions = {"old": OLD, "new": NEW}
    if after:
        opinions = dict(reversed(opinions.items()))
    assert decide(ASSIGN, {"a": ORIGINAL, "t": MOVE, **opinions}) == ("t", "new")
    assert decide(ASSIGN, {"a": ORIGINAL, "old": OLD, "t": MOVE}) == ()


@pytest.mark.parametrize(
    "change",
    [
        MOVE.replace("Roy", "Ray"),
        MOVE.replace("Jo", "Joe"),
        MOVE.replace("press logo", "press logo options"),
        MOVE.replace("transferred", "may transfer"),
    ],
)
def test_break(change: str) -> None:
    """错交出人、错接收人、事项不符或假设均无法构成完整授权链。"""
    assert decide(ASSIGN, {"a": ORIGINAL, "t": change, "new": NEW, "old": OLD}) == ()
    assert decide(ASSIGN, {"t": MOVE, "new": NEW}) == ()
    assert decide(ASSIGN, {"a": ORIGINAL, "old": OLD}) == ()


@pytest.mark.parametrize(
    ("q", "rule", "selection", "second"),
    [
        (
            "关于北峰营的奖品，请给出授权和选择。",
            "北峰营的奖品的唯一决定人是方晨。",
            "方晨为北峰营的奖品选定了相册。",
            "方晨为北峰营的奖品选定了徽章。",
        ),
        (
            "What is the choice for the club pennant? Give the mandate and decision.",
            "For the club pennant, only Meg may choose.",
            "Meg chose ivory for the club pennant.",
            "Meg picked ruby for the club pennant.",
        ),
    ],
)
def test_conflict(q: str, rule: str, selection: str, second: str) -> None:
    """两条冲突意见不能按写入顺序选出赢家。"""
    assert decide(q, {"a": rule, "b": selection}) == ("a", "b")
    assert decide(q, {"a": rule, "b": selection, "c": second}) == ()
    assert decide(q, {"a": rule, "b": second, "c": selection}) == ()


def test_ambiguous() -> None:
    """相互冲突的唯一任命和明示撤销均留空。"""
    assert decide(CN, {"a": AUTH, "b": AUTH.replace("江苑", "李栎"), "c": OK}) == ()
    assert decide(CN, {"a": AUTH, "b": OK, "x": "竹林展台的边框，江苑的签字权已撤销。"}) == ()
    assert (
        decide(
            EN,
            {
                "a": APPROVER,
                "f": FINAL,
                "x": "Tess signing rights for the score for the winter gala were revoked.",
            },
        )
        == ()
    )


def test_continuation() -> None:
    """前任不变须与续任决定一致，不能借他人身份。"""
    keep = "This term for the press logo, Roy keeps sole authority."
    assert decide(ASSIGN, {"r": ORIGINAL, "k": keep, "o": OLD, "n": NEW}) == ("k", "o")
    assert decide(ASSIGN, {"r": ORIGINAL, "k": keep.replace("Roy", "Jo"), "n": NEW}) == ()


def test_existing_intent() -> None:
    """既有具名授权和普通问句不会被新分支改写。"""
    q = "查询叶简给孟岚在南场提货的授权。请只给最新决定。"
    assert decide(q, {"k": "叶简允许孟岚在南场提货。"}) == ("k",)
    assert decide("哪个场地比较好？", {"a": AUTH}) is None


def test_partial_chain_and_duplicate() -> None:
    """孤立续任和越权转交不算，重复消息不能改变已确认的授权。"""
    keep = "This term for the press logo, Roy retains sole authority."
    assert decide(ASSIGN, {"k": keep, "o": OLD}) == ()
    assert decide(ASSIGN, {"a": ORIGINAL, "b": MOVE, "c": NEW, "d": MOVE}) == ("b", "c")
    assert (
        decide(ASSIGN, {"a": ORIGINAL, "b": MOVE, "c": NEW, "d": MOVE.replace("Jo", "Ian")}) == ()
    )


def test_reject_reported_signature() -> None:
    """即使署名相同，传闻和他人补充说明也不是有效原件。"""
    assert decide(CN, {"rule": AUTH, "v": OK + "后来发现系代签。"}) == ()
    assert decide(EN, {"rule": APPROVER, "v": FINAL + " This is an unsigned draft."}) == ()
