"""整篇逐字引用的定向检查。用合成原件检查近名、歧义和限定。"""

from types import MappingProxyType

import pytest

from dmsa.memory.kernel.quote_focus import decide, wants

_ZH = "请原样返回北站《值班细则》的全文，保留标题与附注。"
_ORIGINAL = "北站《值班细则》请提前到岗，雨天例外。仅对工作日生效。"
_EN = "Please reproduce the whole Elm Grove safety bulletin word for word."
_BULLETIN = "Elm Grove safety bulletin. Wear a coat. Closed on holidays. No children."


@pytest.mark.parametrize(
    ("query", "text", "distractor"),
    [
        (_ZH, _ORIGINAL, "南站《值班细则》请准时到岗。"),
        (_ZH, _ORIGINAL, "北站《值班细则补充》按时出勤。"),
        (_ZH, _ORIGINAL, "老北站《值班细则》请提前到岗。"),
        (_ZH, _ORIGINAL, "北站值班细则贴在门口。"),
        (_EN, _BULLETIN, "Elm Grove safety bulletin supplement. Stay indoors."),
        (_EN, _BULLETIN, "Elm Grove safety bulletin was sent by mail."),
        (_EN, _BULLETIN, "Elm Grove safety poster. No children."),
        ("给我《收货规则》原文。", "《收货规则》：先验货。", "依据《收货规则》执行。"),
        (
            "逐字抄录南区的《夜班安排》。",
            "南区《夜班安排》周五值班。",
            "南区《早班安排》周二值班。",
        ),
        (
            'Copy the full text of "High Tide".',
            "High Tide: Gates shut at dusk.",
            "Low Tide: Gates close.",
        ),
        ("Quote ‘Autumn Fair’ in full.", "Autumn Fair\nBring ID.", "About Autumn Fair. Bring ID."),
        (
            "Show the entire report titled “New Routes”.",
            "Title: New Routes. By train.",
            "New Route. By bus.",
        ),
        (
            "Return the complete Maple Gate memo.",
            "MAPLE  GATE MEMO: Please wait.",
            "Maple Gate memos: None.",
        ),
    ],
)
def test_exact(query: str, text: str, distractor: str) -> None:
    """只从精确标题原件取 ID，位置互换后不变，不裁剪原文。"""
    assert wants(query)
    for ids in ({"a": text, "b": distractor}, {"b": distractor, "a": text}):
        rows = MappingProxyType(ids)
        selected = decide(query, rows)
        assert selected == ("a",)
        assert rows[selected[0]] == text
    assert decide(query, {"b": distractor}) is None


@pytest.mark.parametrize(
    "query",
    [
        "请只摘录北站《值班细则》的最后一句。",
        "北站《值班细则》的限制是什么？",
        "逐字给出《甲案》和《乙案》全文。",
        "不要逐字引用《配方》原文。",
        "我想读全文。",
        "Quote the last sentence of the Elm Grove safety bulletin verbatim.",
        "Summarize the complete Elm Grove safety bulletin.",
        "Quote just the heading of the full Elm Grove safety bulletin.",
        "Quote the full restriction for late arrivals.",
        "Copy the entire report.",
        "Quote the complete March memo and May memo.",
        "Quote the entire memo titled 'Snow' and 'Rain'.",
        "Print only the exceptions from this notice verbatim.",
        "Quote the complete '   ' verbatim.",
        "Return the full latest Gate bulletin.",
    ],
)
def test_abstain(query: str) -> None:
    """没有单一明确标题的整篇请求时让原流程处理。"""
    assert not wants(query)
    assert decide(query, {"x": _ORIGINAL, "y": _BULLETIN}) is None


@pytest.mark.parametrize(("query", "body"), [(_ZH, _ORIGINAL), (_EN, _BULLETIN)])
def test_ambiguous(query: str, body: str) -> None:
    """不同来源即使内容相同也不推测，同名差异不能按顺序解决。"""
    assert decide(query, {}) is None
    assert decide(query, {"a": body, "b": body}) is None
    assert decide(query, {"a": body, "b": body + " (updated)"}) is None
    assert not wants(query, day="2028-01-03")
    assert decide(query, {"a": body}, day="2028-01-03") is None


@pytest.mark.parametrize(
    "raw",
    [
        "Elm Grove safety bulletin.",
        "Elm Grove safety bulletin: ...",
        "Elm Grove safety bulletin. See attachment.",
        "Elm Grove safety bulletin. Wear a coat…",
        "The site says: Elm Grove safety bulletin. Stay indoors.",
    ],
)
def test_not_original(raw: str) -> None:
    """空标题、正文指针、引用和截断标记不足以证明完整原文。"""
    assert decide(_EN, {"a": raw}) is None


def test_conflicting_fragment() -> None:
    """同名截断版本不能被静默忽略后选取其余记录。"""
    truncated = "Elm Grove safety bulletin. A newer notice…"
    assert decide(_EN, {"a": _BULLETIN, "b": truncated}) is None
