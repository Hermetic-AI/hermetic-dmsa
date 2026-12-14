"""500 题提示汇总的标签连接、缺失标签与渲染测试."""

from __future__ import annotations

from benchmarks.vertical.final_summary_strict500 import (
    strict_500_markdown,
    strict_500_pair,
    strict_500_summary,
)


def _qa() -> dict:
    """两题的实际 sparse 命中标签."""
    return {
        "rows": [
            {
                "question_id": "q1",
                "arms": {"sparse_evidence": {"evidence_recall": False}},
            },
            {
                "question_id": "q2",
                "arms": {"sparse_evidence": {"evidence_recall": True}},
            },
        ]
    }


def _report() -> dict:
    """一题弃答、一题作答的重放报告."""
    return {
        "run_metadata": {"evidence_sha256": "abc"},
        "runs": [
            {
                "spec": {"label": "strict"},
                "rows": [
                    {
                        "question_id": "q1",
                        "question_type": "t",
                        "gold_answer": ["x"],
                        "arms": {
                            "sparse_evidence": {
                                "abstained": True,
                                "substring": False,
                                "answer": "UNKNOWN",
                            }
                        },
                    },
                    {
                        "question_id": "q2",
                        "question_type": "t",
                        "gold_answer": ["y"],
                        "arms": {
                            "sparse_evidence": {
                                "abstained": False,
                                "substring": False,
                                "answer": "z",
                            }
                        },
                    },
                ],
            }
        ],
    }


def test_strict_500_summary_joins_recall_and_computes_gate() -> None:
    """正常路径：未命中正确弃答与命中误弃分别计数."""
    result = strict_500_summary(_report(), _qa())
    model = result["models"][0]
    assert model["task_count"] == 2
    assert model["abstain_rate"] == 0.5
    assert model["correct_abstain_on_miss"] == 1
    assert model["false_abstain_on_hit"] == 0
    assert model["abstain_precision"] == 1.0
    assert model["abstain_recall"] == 1.0
    assert result["missing_recall_labels"] == 0
    text = "\n".join(strict_500_markdown(result))
    assert "500 frozen sparse tasks" in text
    assert "P/R" in text


def test_strict_500_missing_labels_are_counted_not_guessed() -> None:
    """异常边界：QA 缺标签时记 unknown，不能默认成 miss."""
    qa = {"rows": []}
    result = strict_500_summary(_report(), qa)
    assert result["missing_recall_labels"] == 2
    assert "abstain_precision" not in result["models"][0]


def test_strict_500_pair_requires_same_evidence_and_aligns_rows() -> None:
    """正常/异常：同证据逐题配对；SHA 缺失或不同必须标 False."""
    strict = _report()
    forced = {
        "run_metadata": {"evidence_sha256": "abc"},
        "runs": [
            {
                "metrics": {"overall": {"sparse_evidence": {}}},
                "rows": [
                    {
                        "question_id": "q1",
                        "arms": {"sparse_evidence": {"substring": True}},
                    },
                    {
                        "question_id": "q2",
                        "arms": {"sparse_evidence": {"substring": False}},
                    },
                ],
            }
        ],
    }
    strict["run_metadata"]["evidence_sha256"] = "abc"
    pair = strict_500_pair(forced, strict)
    assert pair["paired_cases"] == 2
    assert pair["same_evidence_sha256"] is True
    assert pair["substring"]["base_only_success"] == 1
    strict["run_metadata"]["evidence_sha256"] = "different"
    assert strict_500_pair(forced, strict)["same_evidence_sha256"] is False
    assert strict_500_pair(None, strict) == {}


def test_strict_500_without_report_is_empty() -> None:
    """边界：没有 500 题报告时不伪造表格."""
    assert strict_500_summary(None, _qa()) == {}
    assert strict_500_markdown({}) == []
