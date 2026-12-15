"""评分器用的标记词与局部上下文判定。

把「旧值是现状还是历史说明」这件事做成可单测的纯函数:

* 历史标记: 曾/原来/不再/no more/moved from…;
* 现状标记: 现居/现在/currently…;
* 含糊标记: 可能/也许/maybe/may still…。

判定只看取值**之前**的一小段上下文, 避免整段命中里的无关标记干扰结论。
"""

from __future__ import annotations

from benchmarks.memory_api.spec import ProbeGold

CLASS_CURRENT = "current"
CLASS_HISTORICAL = "historical"
CLASS_AMBIGUOUS = "ambiguous"

# 局部上下文窗口: 只看取值之前的一小段。
CONTEXT_WINDOW = 20

DEFAULT_HISTORY_MARKERS = (
    "曾",
    "原来",
    "以前",
    "之前",
    "旧址",
    "已从",
    "搬离",
    "不再",
    "已经搬",
    "formerly",
    "used to",
    "no longer",
    "no more",
    "moved from",
    "previously",
    "before moving",
    "historical",
)
DEFAULT_CURRENT_MARKERS = (
    "现居",
    "现在",
    "现住",
    "目前",
    "当前",
    "如今",
    "currently",
    "now lives",
    "now based",
    "today",
)
DEFAULT_AMBIGUITY_MARKERS = (
    "可能",
    "也许",
    "或许",
    "似乎",
    "不确定",
    "大概是",
    "不清楚",
    "maybe",
    "perhaps",
    "possibly",
    "might",
    "may still",
    "may be",
    "not sure",
    "unclear",
)


def fold(text: str) -> str:
    """统一大小写后比较。"""
    return text.casefold()


def contains(text: str, needle: str) -> bool:
    """不区分大小写的子串判断。"""
    return fold(needle) in fold(text)


def has_marker(text: str, markers: tuple[str, ...]) -> bool:
    """文本里是否出现任一标记词。"""
    folded = fold(text)
    return any(fold(marker) in folded for marker in markers)


def classify_occurrence(content: str, index: int, gold: ProbeGold) -> str:
    """判定某个取值在命中里的角色: 现状 / 历史说明 / 无法判定。"""
    history_markers = gold.history_markers or DEFAULT_HISTORY_MARKERS
    ambiguity_markers = gold.ambiguity_markers or DEFAULT_AMBIGUITY_MARKERS
    window = fold(content)[max(0, index - CONTEXT_WINDOW) : index]
    if has_marker(window, DEFAULT_CURRENT_MARKERS):
        return CLASS_CURRENT
    if has_marker(window, history_markers):
        return CLASS_HISTORICAL
    if has_marker(window, ambiguity_markers):
        return CLASS_AMBIGUOUS
    return CLASS_CURRENT


def occurrences(content: str, value: str) -> list[int]:
    """取值的全部出现位置（折算到折后文本的下标）。"""
    folded_content, folded_value = fold(content), fold(value)
    positions: list[int] = []
    start = folded_content.find(folded_value)
    while start != -1:
        positions.append(start)
        start = folded_content.find(folded_value, start + 1)
    return positions


def classify_all(content: str, value: str, gold: ProbeGold) -> list[str]:
    """一个取值在一条命中里的全部角色。"""
    return [classify_occurrence(content, index, gold) for index in occurrences(content, value)]


__all__ = [
    "CLASS_AMBIGUOUS",
    "CLASS_CURRENT",
    "CLASS_HISTORICAL",
    "CONTEXT_WINDOW",
    "DEFAULT_AMBIGUITY_MARKERS",
    "DEFAULT_CURRENT_MARKERS",
    "DEFAULT_HISTORY_MARKERS",
    "classify_all",
    "classify_occurrence",
    "contains",
    "fold",
    "has_marker",
    "occurrences",
]
