"""gold session 未入选行的归因：证据已在上下文却答错，还是无证据仍作答。

为什么需要它：四层交付损耗报表把「未入选」整桶算作检索损失，但 P1 目标要求把
miss 逐条归因——其中有多少题 gold 答案串其实出现在交付文本里（只是不在 gold
session），有多少题是完全没有答案串仍然作答。判定沿用
:mod:`benchmarks.vertical.delivery_loss` 的字符串代理口径，不是人工事实性审计。
"""

from __future__ import annotations

from typing import Any

REASONS = (
    "answer_in_delivered_but_wrong",
    "answer_in_delivered_and_correct",
    "answered_without_answer_in_delivered",
)


def rate(count: int, total: int) -> float | None:
    """返回占比；分母为空时返回 None，不用 0 冒充。"""
    return count / total if total else None


def miss_reason(row: dict[str, Any]) -> str:
    """给一条已作答且 gold 未入选的行归因；不满足前提时抛 ValueError。"""
    if row["selected"]["gold_in_top_k"]:
        raise ValueError("row is not a miss")
    if row["abstained"]:
        raise ValueError("row is abstained")
    delivered = bool(row["delivered"]["answer_in_delivered"])
    correct = bool(row["substring"])
    if delivered:
        return "answer_in_delivered_and_correct" if correct else "answer_in_delivered_but_wrong"
    return "answered_without_answer_in_delivered"


def attribute(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """按 miss 归因逐条统计，并给出 P1 要求的 substantive_answer_on_miss。"""
    misses = [row for row in rows if not row["selected"]["gold_in_top_k"]]
    answered = [row for row in misses if not row["abstained"]]
    reasons = dict.fromkeys(REASONS, 0)
    for row in answered:
        reasons[miss_reason(row)] += 1
    return {
        "n_miss": len(misses),
        "n_miss_answered": len(answered),
        "n_miss_abstained": len(misses) - len(answered),
        "substantive_answer_on_miss": rate(len(answered), len(misses)),
        "wrong_answer_rate_on_miss": rate(
            sum(1 for row in answered if not row["substring"]), len(answered)
        ),
        "reasons": reasons,
        "reason_rates": {name: rate(count, len(answered)) for name, count in reasons.items()},
    }
