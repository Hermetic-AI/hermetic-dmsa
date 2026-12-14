"""时间坐标 A/B 的预注册焦点题型检验与多重比较校正.

目标 1 明确点名 temporal-reasoning 与 knowledge-update。本模块只收集日期、
序号、日期+序号在这两个题型上的 substring 配对检验，并对 6 个探索性比较
统一做 Benjamini-Hochberg FDR 校正；不把未校正 p 包装成显著收益。
"""

from __future__ import annotations

from typing import Any

FOCUS_TYPES = ("temporal-reasoning", "knowledge-update")
FOCUS_ARMS = (
    ("date_only", "sparse_evidence_dated"),
    ("sequence", "sparse_evidence_sequence"),
    ("dated_sequence", "sparse_evidence_dated_sequence"),
)
BASELINE = "sparse_evidence"


def bh_adjust(tests: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """对非 None 的 p 值做 BH-FDR；None 保留且不进入检验族."""
    indexed = [
        (index, float(test["p_value"]))
        for index, test in enumerate(tests)
        if test.get("p_value") is not None
    ]
    ordered = sorted(indexed, key=lambda item: (item[1], item[0]))
    count = len(ordered)
    adjusted: dict[int, float] = {}
    running = 1.0
    for rank in range(count, 0, -1):
        index, p_value = ordered[rank - 1]
        running = min(running, p_value * count / rank)
        adjusted[index] = round(min(1.0, running), 6)
    for index, test in enumerate(tests):
        test["p_value_bh_fdr"] = adjusted.get(index)
    return tests


def _one(
    comparison: str,
    question_type: str,
    test: dict[str, Any],
    accuracy: dict[str, Any] | None = None,
    candidate_arm: str | None = None,
) -> dict[str, Any]:
    """压缩单个 McNemar 结果，保留方向、样本数与准确率."""
    values = test.get("substring") or test
    return {
        "comparison": comparison,
        "question_type": question_type,
        "field": "substring",
        "paired_cases": values.get("paired_cases"),
        "baseline_only_success": values.get("base_only_success"),
        "candidate_only_success": values.get("arm_only_success"),
        "p_value": values.get("mcnemar_p_exact_two_sided"),
        "baseline_e2e_accuracy": (accuracy or {}).get(BASELINE, {}).get(
            "end_to_end_accuracy"
        ),
        "candidate_e2e_accuracy": (accuracy or {}).get(
            candidate_arm or comparison, {}
        ).get("end_to_end_accuracy"),
    }


def focus_tests(
    sequence: dict[str, Any], date_only: dict[str, Any]
) -> dict[str, Any]:
    """从已计算的分题型结果收集 6 个焦点比较并统一校正."""
    tests: list[dict[str, Any]] = []
    by_type = sequence.get("significance_by_type") or {}
    accuracy_by_type = sequence.get("by_question_type") or {}
    for question_type in FOCUS_TYPES:
        comparisons = by_type.get(question_type) or {}
        accuracy = accuracy_by_type.get(question_type) or {}
        for name, arm in FOCUS_ARMS[1:]:
            values = comparisons.get(f"{arm} - {BASELINE}") or {}
            if values:
                tests.append(_one(name, question_type, values, accuracy, arm))
        date_values = (date_only.get("significance_by_type") or {}).get(
            question_type, {}
        ).get(f"sparse_evidence_dated - {BASELINE}")
        if date_values:
            tests.append(_one(
                "date_only", question_type, date_values,
                date_only.get("by_question_type", {}).get(question_type, {}),
                "sparse_evidence_dated",
            ))
    tests.sort(key=lambda item: (item["question_type"], item["comparison"]))
    bh_adjust(tests)
    return {
        "baseline": BASELINE,
        "focus_question_types": list(FOCUS_TYPES),
        "comparisons": ["date_only", "sequence", "dated_sequence"],
        "test_family_size": len(tests),
        "correction": "Benjamini-Hochberg FDR across 6 focus comparisons; exploratory",
        "significant_fdr_0_05": any(
            test.get("p_value_bh_fdr") is not None
            and float(test["p_value_bh_fdr"]) < 0.05
            for test in tests
        ),
        "tests": tests,
        "note": "焦点题型来自原始建议；题型内样本较小，未校正 McNemar 仅作探索。",
    }
