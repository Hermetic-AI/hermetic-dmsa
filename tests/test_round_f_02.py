"""当前分区与局部撤回。只核对调用方提供的可见原件。"""

import pytest

from dmsa.memory.kernel.section_focus import decide, wants

_ZH = "仅查青岚山庄西苑仍在执行的早餐地点原件，撤销通知和其他分区的安排都不收。"
_EN = (
    "Send only the active dinner menu entry for the lower deck at Lake Hotel. "
    "Exclude withdrawals and other sections."
)
_WEST = "青岚山庄西苑的早餐地点是听风亭。"
_EAST = "青岚山庄东苑的早餐地点是木棉阁。"
_LOWER = "At Lake Hotel, the dinner menu for the lower deck is pasta."
_UPPER = "At Lake Hotel, the dinner menu for the upper deck is soup."


@pytest.mark.parametrize(
    ("query", "target", "neighbor", "withdraw", "other"),
    [
        *[
            (
                q,
                _WEST,
                _EAST,
                "青岚山庄西苑撤销了本处的早餐地点安排。",
                "青岚山庄东苑撤销了本处的早餐地点安排。",
            )
            for q in (
                _ZH,
                "帮我翻出青岚山庄西苑的早餐地点记录。只取还有效的那条，撤回了就不用给我。",
                "请找青岚山庄西苑目前有效的早餐地点原文。不要撤回通知。",
                "只找青岚山庄西苑仍在执行的早餐地点原件，撤销通知和别处的安排都不收。",
            )
        ],
        *[
            (
                q,
                _LOWER,
                _UPPER,
                "Lake Hotel withdrew the dinner menu arrangement for the lower deck.",
                "Lake Hotel withdrew the dinner menu arrangement for the upper deck.",
            )
            for q in (
                _EN,
                "Is there still a dinner menu entry for the lower deck at Lake Hotel? "
                "Send only that active record.",
                "Show the current dinner menu record for the lower deck at Lake Hotel. "
                "Omit cancellations.",
                "Please return the active dinner menu entry for the lower deck at Lake Hotel.",
            )
        ],
    ],
)
def test_active_record(query: str, target: str, neighbor: str, withdraw: str, other: str) -> None:
    """交换写入顺序，撤销只影响所属分区，另一分区及通知不能补位。"""
    assert wants(query)
    rows = {"target": target, "neighbor": neighbor}
    for ordered in (rows, dict(reversed(rows.items()))):
        assert decide(query, ordered) == ("target",)
        assert decide(query, {**ordered, "notice": other}) == ("target",)
        assert decide(query, {**ordered, "notice": withdraw}) == ()
        assert decide(query, {**ordered, "notice": other, "local": withdraw}) == ()
    assert decide(query, {"neighbor": neighbor}) == ()
    assert decide(query, {}) == ()
    assert not wants(query, day="2030-01-01")


@pytest.mark.parametrize(
    ("query", "lines"),
    [
        (_ZH, [_WEST, _EAST, "早餐地点安排已撤销。"]),
        (_ZH, [_WEST, _EAST, "青岚山庄西苑的早餐地点是香樟林。"]),
        (_ZH, [_WEST, _EAST, "青岚山庄西苑已撤回安排。"]),
        (_ZH, ["青岚山庄西苑的早餐地点是待定。", _EAST]),
        (_ZH, ["青岚山庄西苑的早餐地点是短桥，东苑是北门。"]),
        (_ZH, ["新青岚山庄西苑的早餐地点是短桥。", _EAST]),
        (_EN, [_LOWER, _UPPER, "The dinner menu was canceled."]),
        (_EN, [_LOWER, _UPPER, "Lake Hotel withdrew the dinner menu for both decks."]),
        (_EN, [_LOWER, _LOWER.replace("pasta", "soup")]),
        (_EN, [_LOWER.replace("Lake Hotel", "Lake Hotel West")]),
        (_EN, [_LOWER.replace("lower deck", "lower deck annex")]),
        (_EN, [_LOWER.replace("pasta", "pending"), _UPPER]),
        (_EN, [_LOWER.replace("pasta", "unknown"), _UPPER]),
        (_EN, [_LOWER.replace("pasta", "pasta, the upper deck gets soup")]),
    ],
)
def test_abstain(query: str, lines: list[str]) -> None:
    """目标缺失、值未确定、撤销含糊、近名和多值均不挑选。"""
    assert decide(query, {str(i): line for i, line in enumerate(lines)}) == ()


@pytest.mark.parametrize(
    "query",
    [
        "青岚山庄西苑的早餐地点记录。",
        "请找历史记录中的青岚山庄西苑目前有效的早餐地点原件。",
        "Send the active dinner menu entry for both decks at Lake Hotel.",
        "青岚山庄的早餐地点是什么？",
        _ZH + "仅限会员。",
        _ZH + "请给出撤销通知。",
        _EN + " Only for adults.",
        _EN + " Include the expiry date.",
        _EN + " Also send the withdrawn record.",
        "Is there a dinner menu at Lake Hotel?",
        "Show the dinner menu for the lower deck at Lake Hotel. Exclude the terrace.",
    ],
)
def test_do_not_claim(query: str) -> None:
    """额外业务要求、普通记录及缺少分区的查询交其他规则。"""
    assert not wants(query)
    assert decide(query, {}) is None


@pytest.mark.parametrize(
    ("query", "formatting", "answer"),
    [
        (_ZH, "请照录完整原文，保留所有限制。缺证就留空。", _WEST),
        (_EN, " Quote each message verbatim. Return nothing if evidence is incomplete.", _LOWER),
    ],
)
def test_clean_entry(query: str, formatting: str, answer: str) -> None:
    """共用入口去掉交付格式后，排除撤销通知的业务要求必须仍然可见。"""
    from dmsa.memory.kernel.verbatim_intent import clean_query

    cleaned = clean_query(query + formatting)
    assert cleaned == query
    assert decide(cleaned, {"ok": answer}) == ("ok",)
