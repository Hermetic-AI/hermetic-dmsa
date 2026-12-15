"""「只差一个因素」的机械核对。

左右两侧之间允许的变化只有四种:

1. 只换问法、只换查询时点或只换检索预算（``query`` / ``valid_at`` /
   ``known_at_revision`` / ``top_k`` 四者中至多变一种）;
2. 增删一条来源;
3. 改一条来源里的一个字段;
4. 交换互不依赖来源的写入顺序。

其余任何变化都说明题目没有控制住变量, 构造期就应被拒绝。
"""

from __future__ import annotations

from typing import Any

FACTOR_QUERY_ONLY = "query_or_time_or_budget"
FACTOR_ADDED = "added_message"
FACTOR_CHANGED = "changed_message"
FACTOR_REORDERED = "reordered"
FACTOR_IDENTICAL = "identical"
ALLOWED_FACTORS = (
    FACTOR_QUERY_ONLY,
    FACTOR_ADDED,
    FACTOR_CHANGED,
    FACTOR_REORDERED,
    FACTOR_IDENTICAL,
)

# 允许变化的检索侧字段: 问法、时间口径与检索预算。
ALLOWED_SEARCH_FIELDS = frozenset({"query", "valid_at", "known_at_revision", "top_k"})


def contents(side: Any) -> list[str]:
    """一侧的来源文本序列。"""
    adds = side["adds"] if isinstance(side, dict) else side.adds
    return [str(add["messages"][0]["content"]) for add in adds]


def requests(side: Any) -> list[dict[str, Any]]:
    """一侧的检索请求序列。"""
    searches = side["searches"] if isinstance(side, dict) else side.searches
    return [dict(item["request"]) for item in searches]


def _is_appended(left_text: list[str], right_text: list[str]) -> bool:
    """一侧是否只是比另一侧多出（末尾）一条来源。"""
    if len(right_text) == len(left_text) + 1:
        return right_text[: len(left_text)] == left_text
    if len(left_text) == len(right_text) + 1:
        return left_text[: len(right_text)] == right_text
    return False


def _search_difference(left: Any, right: Any) -> dict[str, Any]:
    """两侧检索请求的差异: 是否只差一种允许变化的字段。"""
    left_requests, right_requests = requests(left), requests(right)
    if len(left_requests) != len(right_requests):
        return {"compatible": False, "changed_fields": ["probe_count"]}
    changed: set[str] = set()
    for first, second in zip(left_requests, right_requests, strict=False):
        for key in set(first) | set(second):
            if first.get(key) != second.get(key):
                changed.add(key)
    compatible = changed <= ALLOWED_SEARCH_FIELDS and len(changed) <= 1
    return {
        "compatible": compatible,
        "changed_fields": sorted(changed),
    }


def single_factor(left: Any, right: Any) -> dict[str, Any]:
    """核对两侧是否只差一个受控因素。"""
    left_text, right_text = contents(left), contents(right)
    same_adds = left_text == right_text
    search_diff = _search_difference(left, right)
    changed_positions = sum(1 for a, b in zip(left_text, right_text, strict=False) if a != b)
    factor: str | None = None
    if same_adds:
        if not search_diff["changed_fields"]:
            # 两侧完全相同: 「同一输入必须给出同一答案」的稳定性题。
            factor = FACTOR_IDENTICAL
        elif search_diff["compatible"]:
            factor = FACTOR_QUERY_ONLY
        else:
            factor = None
    elif _is_appended(left_text, right_text):
        # 增加来源时, 右侧可以额外挂观测点（历史回看）, 但检索请求必须逐字对齐。
        left_requests, right_requests = requests(left), requests(right)
        prefix_ok = len(right_requests) >= len(left_requests) and right_requests[
            : len(left_requests)
        ] == left_requests
        factor = FACTOR_ADDED if prefix_ok else None
    elif len(left_text) == len(right_text) and changed_positions == 1:
        factor = FACTOR_CHANGED
    elif sorted(left_text) == sorted(right_text):
        factor = FACTOR_REORDERED
    return {
        "factor": factor,
        "single": factor in ALLOWED_FACTORS,
        "added": [text for text in right_text if text not in left_text],
        "removed": [text for text in left_text if text not in right_text],
        "search_changed_fields": search_diff["changed_fields"],
        "search_compatible": search_diff["compatible"],
    }


__all__ = [
    "ALLOWED_FACTORS",
    "ALLOWED_SEARCH_FIELDS",
    "FACTOR_ADDED",
    "FACTOR_CHANGED",
    "FACTOR_QUERY_ONLY",
    "FACTOR_REORDERED",
    "contents",
    "requests",
    "single_factor",
]
