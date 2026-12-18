"""核对失权句中的时间副词、所有格和近名。"""

import pytest

from dmsa.memory.kernel.delegation_focus import decide


@pytest.mark.parametrize("name", ["黄雨", "黄雨青"])
@pytest.mark.parametrize(
    "loss", ["目前无权", "暂时无权", "已没有签字权", "不具备审批权", "已失去签字权"]
)
def test_qualified_denial(name: str, loss: str) -> None:
    """副词不能被当作姓名后缀。"""
    query = "我要核对青禾社的桌布，只引授权规则和有权人签字的选择。"
    rows = {
        "grant": "青禾社的桌布只授权黄雨一人拍板。",
        "loss": f"{name}{loss}，事项为青禾社的桌布。",
        "vote": "黄雨签字选定青禾社的桌布为白色。",
    }
    assert decide(query, rows) == (() if name == "黄雨" else ("grant", "vote"))


@pytest.mark.parametrize("name", ["Pete", "Peter"])
@pytest.mark.parametrize(
    "loss",
    [
        " now has no authority",
        " has no signing rights",
        " cannot sign",
        "’s authority was revoked",
        "'s signing rights were withdrawn",
    ],
)
def test_english_denial(name: str, loss: str) -> None:
    """英文所有格不改变撤权对象。"""
    query = "Check the arch design for Ice Bay. Give the authorization rule and decision."
    rows = {
        "grant": "Only Pete may decide the arch design for Ice Bay.",
        "loss": f"{name}{loss} for the arch design for Ice Bay.",
        "vote": "Pete signed off on circles as the arch design for Ice Bay.",
    }
    assert decide(query, rows) == (() if name == "Pete" else ("grant", "vote"))
