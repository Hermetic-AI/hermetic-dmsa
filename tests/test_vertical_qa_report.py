"""配对对比摘要的正常与边界行为."""

from __future__ import annotations

from typing import Any

import pytest

from benchmarks.vertical.qa_report import KEY_METRICS, markdown, paired_summary


def _report() -> dict[str, object]:
    """构造一个两臂的最小报告."""
    return {
        "run_metadata": {"arms": ["sparse_evidence", "sparse_evidence_dated"]},
        "metrics": {
            "overall": {
                "sparse_evidence": {
                    "task_count": 2,
                    "answer_accuracy": 0.5,
                    "end_to_end_accuracy": 0.5,
                    "mean_f1": 0.4,
                    "evidence_recall": 0.7,
                },
                "sparse_evidence_dated": {
                    "task_count": 2,
                    "answer_accuracy": 0.75,
                    "end_to_end_accuracy": 0.75,
                    "mean_f1": 0.6,
                    "evidence_recall": 0.7,
                },
            },
            "by_question_type": {
                "temporal-reasoning": {
                    "sparse_evidence": {"end_to_end_accuracy": 0.25},
                    "sparse_evidence_dated": {"end_to_end_accuracy": 0.5},
                }
            },
        },
    }


def test_paired_summary_computes_deltas_against_first_arm() -> None:
    """正常路径：差值以第一个臂为基线，缺失指标保持 None."""
    summary = paired_summary(_report())
    assert set(summary["arms"]) == {"sparse_evidence", "sparse_evidence_dated"}
    deltas = summary["deltas"]["sparse_evidence_dated - sparse_evidence"]
    assert deltas["answer_accuracy"] == 0.25
    assert deltas["end_to_end_accuracy"] == 0.25
    assert deltas["abstain_rate"] is None
    assert summary["by_type"]["temporal-reasoning"]["sparse_evidence_dated"][
        "end_to_end_accuracy"
    ] == 0.5


def test_paired_summary_without_arms() -> None:
    """边界：没有臂时各视图为空，不抛异常."""
    summary = paired_summary({"run_metadata": {}, "metrics": {}})
    assert summary["arms"] == {}
    assert summary["deltas"] == {}
    assert summary["by_type"] == {}
    assert "Paired comparison" in markdown(summary)


def test_markdown_renders_arms_and_deltas() -> None:
    """正常路径：Markdown 含两臂与差值表头."""
    text = markdown(paired_summary(_report()))
    assert "| Arm | " + " | ".join(KEY_METRICS) + " |" in text
    assert "sparse_evidence_dated - sparse_evidence" in text
    assert "| temporal-reasoning | 0.250 | 0.500 |" in text


def _binary_report(pairs: list[tuple[bool, bool]]) -> dict[str, object]:
    """构造配对样本：每项为 (baseline 是否成功, 对照臂是否成功)."""
    rows = []
    for left, right in pairs:
        rows.append(
            {
                "arms": {
                    "base": {"substring": left, "abstained": not left},
                    "arm": {"substring": right, "abstained": not right},
                }
            }
        )
    return {"run_metadata": {"arms": ["base", "arm"]}, "rows": rows}


def test_paired_significance_exact_binomial() -> None:
    """正常路径：10 个不一致对中 1:9，双侧精确 p=22/1024."""
    pairs = [(True, False)] + [(False, True)] * 9 + [(True, True), (False, False)]
    summary = paired_summary(_binary_report(pairs))
    values = summary["significance"]["arm - base"]["substring"]
    assert values["paired_cases"] == 12
    assert values["base_only_success"] == 1
    assert values["arm_only_success"] == 9
    assert values["both_success"] == 1
    assert values["both_fail"] == 1
    assert values["mcnemar_p_exact_two_sided"] == 0.021484


def test_paired_significance_without_discordant_pairs() -> None:
    """边界：两臂完全一致时 p 为 None，而不是除零."""
    summary = paired_summary(_binary_report([(True, True), (False, False)]))
    values = summary["significance"]["arm - base"]["substring"]
    assert values["base_only_success"] == 0
    assert values["arm_only_success"] == 0
    assert values["mcnemar_p_exact_two_sided"] is None


def test_paired_f1_bootstrap_is_deterministic_and_handles_empty() -> None:
    """正常/边界：固定种子可复现；空输入不构造区间."""
    from benchmarks.vertical.qa_stats import paired_f1_bootstrap

    rows = [
        {"arms": {"base": {"f1": 0.2}, "arm": {"f1": 0.4}}},
        {"arms": {"base": {"f1": 0.5}, "arm": {"f1": 0.5}}},
    ]
    first = paired_f1_bootstrap(rows, "base", "arm", iterations=100)
    second = paired_f1_bootstrap(rows, "base", "arm", iterations=100)
    assert first == second
    assert first["mean_f1_delta"] == 0.1
    assert first["ci95_low"] <= first["mean_f1_delta"] <= first["ci95_high"]
    empty = paired_f1_bootstrap([], "base", "arm", iterations=100)
    assert empty["mean_f1_delta"] is None
    assert empty["ci95_low"] is None


def _raw_report() -> dict[str, Any]:
    """构造首行漏判、完整输出可命中的敏感性样本."""
    return {
        "run_metadata": {"arms": ["a"]},
        "rows": [
            {
                "gold_answer": ["Business Administration"],
                "arms": {
                    "a": {
                        "abstained": False,
                        "substring": False,
                        "answer_raw": (
                            "Here is what I found:\nYou graduated with a degree in "
                            "Business Administration."
                        ),
                        "eval_tokens": 128,
                    }
                },
            },
            {
                "gold_answer": ["Target"],
                "arms": {
                    "a": {
                        "abstained": False,
                        "substring": True,
                        "answer_raw": "Target",
                        "eval_tokens": 8,
                    }
                },
            },
            {
                "gold_answer": ["UNKNOWN"],
                "arms": {
                    "a": {
                        "abstained": True,
                        "substring": False,
                        "answer_raw": "",
                        "eval_tokens": 0,
                    }
                },
            },
        ],
    }


def test_paired_summary_supports_non_first_baseline() -> None:
    """正常路径：可指定 sparse 为基线，no_memory 不再被当作比较基准."""
    report = _binary_report([(True, False), (False, True)])
    summary = paired_summary(report, baseline="arm")
    assert summary["baseline"] == "arm"
    assert "base - arm" in summary["deltas"]
    assert "arm - base" not in summary["significance"]
    values = summary["significance"]["base - arm"]["substring"]
    assert values["base_only_success"] == 1
    assert values["arm_only_success"] == 1


def test_paired_summary_rejects_unknown_baseline() -> None:
    """异常路径：基线臂不存在时明确报错，不静默退回首个臂."""
    with pytest.raises(ValueError, match="baseline arm not found"):
        paired_summary(_report(), baseline="missing")


def test_raw_answer_sensitivity_counts_extraction_loss() -> None:
    """正常路径：完整输出命中但首行漏判要单独计数，弃答不进分母."""
    summary = paired_summary(_raw_report())
    values = summary["raw_sensitivity"]["a"]
    assert values["answered"] == 2
    assert values["truncated_at_128_tokens"] == 1
    assert values["compared"] == 2
    assert values["extracted_accuracy"] == 0.5
    assert values["full_raw_substring_accuracy"] == 1.0
    assert values["raw_only_hits"] == 1
    assert values["extracted_only_hits"] == 0
    text = markdown(summary)
    assert "Answer extraction sensitivity" in text
    assert "full-raw substring" in text


def test_raw_answer_sensitivity_skips_legacy_rows() -> None:
    """边界：旧结果没有 answer_raw 时不输出该臂，也不报错."""
    report = _raw_report()
    for row in report["rows"]:
        for values in row["arms"].values():
            values.pop("answer_raw")
    summary = paired_summary(report)
    assert summary["raw_sensitivity"] == {}
