"""时间坐标焦点检验与 BH-FDR 的正常/边界测试."""

from __future__ import annotations

from benchmarks.vertical.sequence_focus_tests import bh_adjust, focus_tests


def _test(p: float | None, base: int = 5, arm: int = 6) -> dict:
    """构造最小 McNemar 结果."""
    return {
        "substring": {
            "paired_cases": 100,
            "base_only_success": base,
            "arm_only_success": arm,
            "mcnemar_p_exact_two_sided": p,
        }
    }


def test_bh_adjust_monotone_and_none_preserved() -> None:
    """正常路径：BH 校正保持顺序，None 不进入检验族."""
    tests = [
        {"p_value": 0.01},
        {"p_value": 0.04},
        {"p_value": 0.03},
        {"p_value": None},
    ]
    result = bh_adjust(tests)
    assert [item["p_value_bh_fdr"] for item in result] == [0.03, 0.04, 0.04, None]


def test_focus_tests_collects_six_comparisons_and_accuracy() -> None:
    """正常路径：两题型 × 三臂，保留准确率、配对方向与校正 q."""
    types = ("temporal-reasoning", "knowledge-update")
    arms = {
        "sequence": "sparse_evidence_sequence",
        "dated_sequence": "sparse_evidence_dated_sequence",
    }
    significance: dict[str, dict] = {}
    accuracy: dict[str, dict] = {}
    for question_type in types:
        significance[question_type] = {}
        accuracy[question_type] = {
            "sparse_evidence": {"end_to_end_accuracy": 0.3},
        }
        for arm in arms.values():
            significance[question_type][f"{arm} - sparse_evidence"] = _test(0.5)
            accuracy[question_type][arm] = {"end_to_end_accuracy": 0.32}
    date_only = {
        "significance_by_type": {
            question_type: {
                "sparse_evidence_dated - sparse_evidence": _test(0.2)
            }
            for question_type in types
        }
    }
    result = focus_tests(
        {"significance_by_type": significance, "by_question_type": accuracy},
        date_only,
    )
    assert result["test_family_size"] == 6
    assert len(result["tests"]) == 6
    assert result["significant_fdr_0_05"] is False
    sequence = next(
        item for item in result["tests"]
        if item["question_type"] == "temporal-reasoning"
        and item["comparison"] == "sequence"
    )
    assert sequence["baseline_e2e_accuracy"] == 0.3
    assert sequence["candidate_e2e_accuracy"] == 0.32
    assert sequence["paired_cases"] == 100
    assert sequence["p_value_bh_fdr"] is not None


def test_focus_tests_empty_input_does_not_invent_tests() -> None:
    """边界：缺报告时检验族为 0，不生成 p 值或显著性结论."""
    result = focus_tests({}, {})
    assert result["test_family_size"] == 0
    assert result["tests"] == []
    assert result["significant_fdr_0_05"] is False
