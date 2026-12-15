"""把证据正文裁到剩余预算内 (装包器的截断口径)."""

from __future__ import annotations

from dmsa.memory.coding.budget import estimate_tokens

# 截断后的正文短于该值时直接放弃, 避免只有来源头没有内容的噪声条目。
MIN_TRUNCATED_CHARS = 160


def fit_text(source: str, body: str, char_budget: int, token_budget: int) -> str | None:
    """把正文裁到剩余预算内; 预算不足时保留可辨识前缀并显式标记截断."""
    marker = "\n[truncated]"
    room = min(len(body), char_budget - len(source) - len(marker))
    if room < MIN_TRUNCATED_CHARS:
        return None
    if estimate_tokens(source + body[:room] + marker) <= token_budget:
        return source + body[:room] + marker
    low, high = 0, room
    while low < high:
        middle = (low + high + 1) // 2
        if estimate_tokens(source + body[:middle] + marker) <= token_budget:
            low = middle
        else:
            high = middle - 1
    if low < MIN_TRUNCATED_CHARS:
        return None
    return source + body[:low] + marker


__all__ = ["MIN_TRUNCATED_CHARS", "fit_text"]
