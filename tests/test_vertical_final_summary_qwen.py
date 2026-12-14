"""Qwen3-TEI 汇总的正常、缺失与配对对齐测试."""

from __future__ import annotations

from typing import Any

from benchmarks.vertical.final_summary_qwen import qwen_markdown, qwen_summary


def _retrieval() -> dict[str, Any]:
    """最小检索报告."""
    return {
        "run_metadata": {"embedder": {"model": "Qwen3-Embedding-0.6B"}},
        "metrics": {
            "overall": {
                "sparse": {"recall_any@5": 0.7, "mrr": 0.4},
                "hybrid": {"recall_any@5": 0.95, "mrr": 0.78},
            },
            "by_question_type": {"t": {"hybrid": {"recall_any@5": 1.0}}},
        },
    }


def _qa(success: bool) -> dict[str, Any]:
    """最小问答重放报告."""
    return {
        "runs": [
            {
                "spec": {"label": "4b"},
                "record_count": 1,
                "error_count": 0,
                "metrics": {
                    "overall": {
                        "hybrid_evidence": {
                            "end_to_end_accuracy": 0.3,
                            "preference": {"embedding_scorable_tasks": 1},
                        }
                    },
                    "by_question_type": {
                        "t": {
                            "hybrid_evidence": {
                                "end_to_end_accuracy": 1.0,
                                "mean_f1": 1.0,
                            }
                        }
                    },
                },
                "rows": [
                    {
                        "question_id": "q1",
                        "question_type": "t",
                        "arms": {"hybrid_evidence": {"substring": success, "f1": 1.0}},
                    }
                ],
            }
        ]
    }


def test_qwen_summary_combines_retrieval_and_qa_pairs() -> None:
    """正常路径：检索指标、问答指标与相对 sparse 的胜负同时输出."""
    qa_v2 = {
        "metrics": {
            "by_question_type": {
                "t": {"sparse_evidence": {"end_to_end_accuracy": 0.0, "mean_f1": 0.1}}
            }
        },
        "rows": [
            {"question_id": "q1", "arms": {"sparse_evidence": {"substring": False}}}
        ],
    }
    result = qwen_summary(_retrieval(), _qa(True), qa_v2)
    assert result["retrieval"]["hybrid"]["recall_any@5"] == 0.95
    assert result["retrieval_by_type_r5"]["t"]["hybrid"] == 1.0
    assert result["hybrid_qa"]["end_to_end_accuracy"] == 0.3
    assert result["hybrid_vs_sparse_mcnemar"]["arm_only_success"] == 1
    assert result["hybrid_f1_bootstrap_vs_sparse"]["paired_cases"] == 1
    assert result["qa_significance_by_type"]["t"]["arm_only_success"] == 1
    assert (
        result["qa_by_question_type"]["t"]["hybrid_evidence"]["end_to_end_accuracy"]
        == 1.0
    )
    assert (
        result["qa_by_question_type"]["t"]["sparse_evidence"]["end_to_end_accuracy"]
        == 0.0
    )
    text = "\n".join(qwen_markdown({"qwen3_tei": result}))
    assert "Qwen3-Embedding-0.6B" in text
    assert "hybrid-only=1" in text
    assert "F1 Δ=" in text


def test_qwen_summary_without_optional_results_is_empty() -> None:
    """边界：没有 Qwen 结果时不生成伪指标或 Markdown 段."""
    assert qwen_summary(None, None, {"rows": []}) == {}
    assert qwen_markdown({}) == []


def test_qwen_summary_retrieval_only_does_not_pair_missing_qa() -> None:
    """边界：只有检索结果时保留检索表，问答配对为空."""
    result = qwen_summary(_retrieval(), None, {"rows": []})
    assert result["hybrid_qa"] == {}
    assert result["hybrid_vs_sparse_mcnemar"] == {}
