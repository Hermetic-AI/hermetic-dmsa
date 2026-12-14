"""检索配对检验的正常、缺失臂与分题型测试."""

from __future__ import annotations

from typing import Any

from benchmarks.vertical.retrieval_stats import paired_retrieval


def _row(question_type: str, sparse: dict[str, bool], hybrid: dict[str, bool]) -> dict[str, Any]:
    """构造 recall 布尔值检索行."""
    return {
        "question_type": question_type,
        "arms": {
            "sparse": {
                "recall_any": {"1": sparse["r1"], "5": sparse["r5"]},
                "recall_all": {"5": sparse["all5"]},
            },
            "hybrid": {
                "recall_any": {"1": hybrid["r1"], "5": hybrid["r5"]},
                "recall_all": {"5": hybrid["all5"]},
            },
        },
    }


def test_paired_retrieval_reports_hybrid_only_wins() -> None:
    """正常路径：hybrid 独有的命中计入 arm_only，并按题型分层."""
    rows = [_row("t", {"r1": False, "r5": False, "all5": False},
                 {"r1": True, "r5": True, "all5": False})]
    result = paired_retrieval(rows)
    assert result["overall"]["r1"]["arm_only_success"] == 1
    assert result["overall"]["r5"]["base_only_success"] == 0
    assert result["overall"]["all5"]["paired_cases"] == 1
    assert "t" in result["by_question_type"]


def test_paired_retrieval_skips_rows_missing_arm() -> None:
    """边界：只有 sparse 的行不进入配对分母."""
    row = _row("t", {"r1": True, "r5": True, "all5": True},
               {"r1": True, "r5": True, "all5": True})
    del row["arms"]["hybrid"]
    result = paired_retrieval([row])
    assert result["overall"]["r1"]["paired_cases"] == 0
    assert result["overall"]["r1"]["mcnemar_p_exact_two_sided"] is None
