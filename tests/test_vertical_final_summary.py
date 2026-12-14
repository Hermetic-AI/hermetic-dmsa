"""最终汇总的正常与边界测试."""

from __future__ import annotations

from typing import Any

from benchmarks.vertical.final_summary import render_markdown, summarize
from benchmarks.vertical.final_summary_sequence import sequence_ab_summary


def _qa() -> dict[str, Any]:
    """最小 v2 报告."""
    return {
        "run_metadata": {"arms": ["sparse_evidence"]},
        "metrics": {"overall": {"sparse_evidence": {"end_to_end_accuracy": 0.2}}},
        "rows": [
            {
                "question_id": "q1",
                "question_type": "t",
                "arms": {"sparse_evidence": {"substring": False}},
            }
        ],
    }


def _retrieval() -> dict[str, Any]:
    """最小检索报告."""
    return {
        "metrics": {
            "overall": {"sparse": {"recall_any@5": 0.7, "mrr": 0.4}},
            "by_question_type": {"t": {"sparse": {"recall_any@5": 0.7}}},
        }
    }


def _hybrid_qa() -> dict[str, Any]:
    """最小 hybrid 重放报告."""
    return {
        "runs": [
            {
                "spec": {"label": "4b"},
                "metrics": {"overall": {"hybrid_evidence": {"end_to_end_accuracy": 0.28}}},
                "rows": [
                    {
                        "question_id": "q1",
                        "arms": {"hybrid_evidence": {"substring": True}},
                    }
                ],
            }
        ]
    }


def _compare(label: str, accuracy: float) -> dict[str, Any]:
    """最小模型对照报告."""
    return {
        "runs": [
            {
                "spec": {"label": label},
                "record_count": 1,
                "metrics": {"overall": {"sparse_evidence": {"end_to_end_accuracy": accuracy}}},
            }
        ]
    }


def _sweep() -> dict[str, Any]:
    """最小门 sweep 报告."""
    return {"metrics": {"overall": {"gate@0.5": {"end_to_end_accuracy": 0.17}}}}


def test_summarize_combines_all_sources_and_significance() -> None:
    """正常路径：六类结果合并，hybrid 配对检验方向正确."""
    summary = summarize(
        _qa(),
        _retrieval(),
        _hybrid_qa(),
        _compare("4b", 0.28),
        _compare("8b", 0.23),
        _sweep(),
    )
    assert summary["official_score"] is None
    assert summary["hybrid_qa"]["end_to_end_accuracy"] == 0.28
    assert summary["qa_v2"]["sparse_evidence"]["end_to_end_accuracy"] == 0.0
    sig = summary["hybrid_vs_sparse_mcnemar"]
    assert sig["paired_cases"] == 1
    assert sig["arm_only_success"] == 1
    assert summary["model_compare_120"][0]["label"] == "4b"
    assert summary["gate_sweep"]["gate@0.5"]["end_to_end_accuracy"] == 0.17
    text = render_markdown(summary)
    assert "hybrid vs sparse paired" in text
    assert "official_score: null" in text


def test_preference_markdown_keeps_arm_as_separate_column() -> None:
    """回归：偏好表臂名后必须有分隔符，不能与第一个数值粘在同一单元格."""
    summary = _summarize_minimal()
    summary["qa_v2"]["sparse_evidence"]["preference"] = {
        "prefer_hit_rate": 0.2,
        "prefer_hit_rate_scorable_only": 0.4,
        "prefer_all_entities_hit_rate_scorable_only": 0.2,
        "mean_prefer_entity_recall": 0.3,
        "rule_binary_scorable_tasks": 15,
        "embedding_scorable_tasks": 30,
        "embedding_coverage": 1.0,
        "mean_embedding_similarity": 0.5,
        "prefer_content_scorable_tasks": 29,
        "prefer_content_hit_rate_scorable_only": 0.7,
        "prefer_content_all_terms_hit_rate_scorable_only": 0.1,
        "mean_prefer_content_recall": 0.36,
        "avoid_content_scorable_tasks": 25,
        "avoid_content_hit_rate_scorable_only": 0.4,
    }
    text = render_markdown(summary)
    assert "| sparse_evidence | 0.2 | 0.4 | 0.2 | 0.3 | 15 | 30 / 1.0 | 0.5 |" in text
    assert "| sparse_evidence | 29 | 0.7 | 0.1 | 0.36 | 25 | 0.4 |" in text
    assert "not semantic verdict" in text


def _summarize_minimal() -> dict[str, Any]:
    """构造渲染测试用最小汇总。"""
    return summarize(
        _qa(),
        _retrieval(),
        _hybrid_qa(),
        _compare("4b", 0.28),
        _compare("8b", 0.23),
        _sweep(),
    )


def test_qwen_diagnostic_reports_stay_out_of_main_model_entries() -> None:
    """回归：诊断报告按组保存，不能混入 Qwen 主模型表或配对."""
    summary = summarize(
        _qa(),
        _retrieval(),
        _hybrid_qa(),
        _compare("4b", 0.28),
        _compare("8b", 0.23),
        _sweep(),
        qwen_model_compare=_compare("qwen-4b", 0.33),
        qwen_diagnostic_reports=[_compare("qwen-diagnostic", 0.03)],
    )
    diagnostics = summary["qwen_prompt_diagnostics"]
    assert len(diagnostics) == 1
    assert diagnostics[0][0]["label"] == "qwen-diagnostic"
    models = summary["qwen_hybrid_models_120"]["models"]
    assert [model["label"] for model in models] == ["qwen-4b"]


def test_summarize_handles_missing_optional_sections() -> None:
    """边界：没有模型对照或 hybrid 行时不崩溃，指标为空."""
    empty_compare = {"runs": []}
    summary = summarize(
        _qa(),
        {"metrics": {}},
        {"runs": [{"metrics": {}, "rows": []}]},
        empty_compare,
        empty_compare,
        {"metrics": {}},
    )
    assert summary["model_compare_120"] == []
    assert summary["forced_answer_compare_120"] == []
    assert summary["retrieval"] == {}


def test_sequence_ab_summary_includes_type_tests_and_admission() -> None:
    """正常路径：序号 A/B 输出分题型配对检验、混淆计数和 admission."""
    report = {
        "run_metadata": {"arms": ["sparse_evidence", "sparse_evidence_sequence"]},
        "rows": [
            {
                "question_id": "q1",
                "question_type": "temporal-reasoning",
                "variants": {
                    "plain": {
                        "admitted": 2,
                        "n_sessions": 3,
                        "reasons": {"novel": 2, "redundant": 1},
                    },
                    "sequence": {
                        "admitted": 3,
                        "n_sessions": 3,
                        "sequenced_sessions": 3,
                        "write_sequence_last": 3,
                        "reasons": {"novel": 3},
                    },
                },
                "arms": {
                    "sparse_evidence": {
                        "substring": False,
                        "abstained": False,
                        "evidence_recall": False,
                    },
                    "sparse_evidence_sequence": {
                        "substring": True,
                        "abstained": False,
                        "evidence_recall": True,
                    },
                },
            }
        ],
    }
    result = sequence_ab_summary(report)
    assert result["baseline"] == "sparse_evidence"
    assert (
        result["by_question_type"]["temporal-reasoning"]["sparse_evidence_sequence"][
            "end_to_end_accuracy"
        ]
        == 1.0
    )
    test = result["significance_by_type"]["temporal-reasoning"][
        "sparse_evidence_sequence - sparse_evidence"
    ]["substring"]
    assert test["arm_only_success"] == 1
    assert result["admission"]["sequence"]["sequenced_sessions"] == 3
    assert result["admission"]["plain"]["reasons"]["redundant"] == 1
    date_report = {
        "run_metadata": {"arms": ["sparse_evidence", "sparse_evidence_dated"]},
        "rows": [
            {
                "question_id": "q1",
                "question_type": "temporal-reasoning",
                "variants": {
                    "plain": {"admitted": 2, "n_sessions": 3, "reasons": {"novel": 2}},
                    "dated": {"admitted": 3, "n_sessions": 3, "reasons": {"novel": 3}},
                },
                "arms": {
                    "sparse_evidence": {"substring": False, "abstained": False},
                    "sparse_evidence_dated": {"substring": True, "abstained": False},
                },
            }
        ],
    }
    with_date = sequence_ab_summary(report, date_report=date_report)
    date_ab = with_date["date_only_ab"]
    assert date_ab["significance"]["substring"]["arm_only_success"] == 1
    assert date_ab["admission"]["dated"]["admitted"] == 3
    assert "temporal-reasoning" in result["f1_bootstrap_by_focus_type"]
    temporal = result["f1_bootstrap_by_focus_type"]["temporal-reasoning"]
    assert temporal["sparse_evidence_sequence"]["paired_cases"] == 1


def test_sequence_ab_summary_without_rows_is_empty() -> None:
    """边界：空报告不崩溃，也不伪造基线或检验结果."""
    result = sequence_ab_summary({"run_metadata": {"arms": []}, "rows": []})
    assert result["arms"] == {}
    assert result["baseline"] is None
    assert result["significance_vs_sparse"] == {}
    assert result["admission"] == {}
