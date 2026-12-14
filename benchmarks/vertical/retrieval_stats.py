"""检索层逐题配对显著性：把 recall 布尔值做 McNemar 精确检验."""

from __future__ import annotations

from typing import Any

from benchmarks.vertical.qa_stats import paired_binary


def paired_retrieval(
    rows: list[dict[str, Any]], baseline: str = "sparse", arm: str = "hybrid"
) -> dict[str, Any]:
    """对 R@1/R@5/all-gold@5 分别计算 sparse vs hybrid."""
    paired_rows: list[dict[str, Any]] = []
    for row in rows:
        left = row.get("arms", {}).get(baseline)
        right = row.get("arms", {}).get(arm)
        if left is None or right is None:
            continue
        paired_rows.append(
            {
                "question_type": row.get("question_type"),
                "arms": {
                    baseline: {
                        "r1": bool(left.get("recall_any", {}).get("1")),
                        "r5": bool(left.get("recall_any", {}).get("5")),
                        "all5": bool(left.get("recall_all", {}).get("5")),
                    },
                    arm: {
                        "r1": bool(right.get("recall_any", {}).get("1")),
                        "r5": bool(right.get("recall_any", {}).get("5")),
                        "all5": bool(right.get("recall_all", {}).get("5")),
                    },
                },
            }
        )
    result: dict[str, Any] = {}
    for field in ("r1", "r5", "all5"):
        result[field] = paired_binary(paired_rows, baseline, arm, field)
    by_type: dict[str, Any] = {}
    for question_type in sorted({row["question_type"] for row in paired_rows}):
        subset = [row for row in paired_rows if row["question_type"] == question_type]
        by_type[question_type] = {
            field: paired_binary(subset, baseline, arm, field)
            for field in ("r1", "r5", "all5")
        }
    return {"overall": result, "by_question_type": by_type}
