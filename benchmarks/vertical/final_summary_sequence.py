"""最终汇总中的序号 A/B：分题型配对检验与写入 admission 统计."""

from __future__ import annotations

from typing import Any

from benchmarks.vertical.final_summary_metrics import pick_metrics
from benchmarks.vertical.qa_metrics import aggregate
from benchmarks.vertical.qa_stats import paired_f1_bootstrap, paired_significance
from benchmarks.vertical.scoring import refresh_preference_rules
from benchmarks.vertical.sequence_focus_tests import FOCUS_TYPES, focus_tests

F1_FOCUS_TYPES = FOCUS_TYPES


def _focus_f1(rows: list[dict[str, Any]], arms: list[str], baseline: str | None) -> dict[str, Any]:
    """只对原假设点名的两个题型算配对 F1 区间，避免全类型重复 bootstrap."""
    if baseline is None:
        return {}
    result: dict[str, Any] = {}
    for question_type in F1_FOCUS_TYPES:
        subset = [row for row in rows if row.get("question_type") == question_type]
        if not subset:
            continue
        result[question_type] = {
            arm: paired_f1_bootstrap(subset, baseline, arm) for arm in arms if arm != baseline
        }
    return result


def _admission_summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """汇总各写入变体的 admission 原因与序号计数."""
    admission: dict[str, Any] = {}
    for row in rows:
        for variant, info in (row.get("variants") or {}).items():
            bucket = admission.setdefault(
                variant,
                {
                    "questions": 0,
                    "admitted": 0,
                    "sessions": 0,
                    "sequenced_sessions": 0,
                    "write_sequence_last": 0,
                    "reasons": {},
                },
            )
            bucket["questions"] += 1
            bucket["admitted"] += int(info.get("admitted") or 0)
            bucket["sessions"] += int(info.get("n_sessions") or 0)
            bucket["sequenced_sessions"] += int(info.get("sequenced_sessions") or 0)
            bucket["write_sequence_last"] += int(info.get("write_sequence_last") or 0)
            for reason, count in (info.get("reasons") or {}).items():
                bucket["reasons"][reason] = bucket["reasons"].get(reason, 0) + int(count)
    return admission


def _date_only_ab(report: dict[str, Any]) -> dict[str, Any]:
    """从 v2 重算日期单臂配对与 admission；缺任一臂时返回空块."""
    rows = report.get("rows", [])
    arms = report.get("run_metadata", {}).get("arms", [])
    if "sparse_evidence" not in arms or "sparse_evidence_dated" not in arms:
        return {}
    refresh_preference_rules(rows)
    tests = paired_significance(report, baseline="sparse_evidence")
    by_type: dict[str, Any] = {}
    accuracy_by_type: dict[str, Any] = {}
    metrics = aggregate(rows, tuple(arms))
    for question_type in FOCUS_TYPES:
        subset = [row for row in rows if row.get("question_type") == question_type]
        by_type[question_type] = paired_significance(
            {**report, "rows": subset}, baseline="sparse_evidence"
        )
        type_metrics = metrics["by_question_type"].get(question_type, {})
        accuracy_by_type[question_type] = {
            arm: pick_metrics({"overall": {arm: values}}, arm)
            for arm, values in type_metrics.items()
        }
    name = "sparse_evidence_dated - sparse_evidence"
    return {
        "comparison": name,
        "significance": tests.get(name, {}),
        "significance_by_type": by_type,
        "by_question_type": accuracy_by_type,
        "f1_bootstrap": paired_f1_bootstrap(rows, "sparse_evidence", "sparse_evidence_dated"),
        "admission": _admission_summary(rows),
    }


def sequence_ab_summary(
    report: dict[str, Any], date_report: dict[str, Any] | None = None
) -> dict[str, Any]:
    """汇总序号 A/B：总体、分题型配对检验、写入 admission 变化."""
    arms = list(report.get("run_metadata", {}).get("arms", []))
    rows = report.get("rows", [])
    refresh_preference_rules(rows)
    metrics = aggregate(rows, tuple(arms))
    baseline = "sparse_evidence" if "sparse_evidence" in arms else (arms[0] if arms else None)

    def significance(subset: list[dict[str, Any]]) -> dict[str, Any]:
        """在指定题集上计算相对同一基线的配对检验."""
        if baseline is None:
            return {}
        return paired_significance(
            {**report, "rows": subset, "metrics": metrics}, baseline=baseline
        )

    by_type: dict[str, Any] = {}
    significance_by_type: dict[str, Any] = {}
    for question_type, type_arms in metrics["by_question_type"].items():
        by_type[question_type] = {
            arm: pick_metrics({"overall": {arm: values}}, arm) for arm, values in type_arms.items()
        }
        subset = [row for row in rows if row.get("question_type") == question_type]
        significance_by_type[question_type] = significance(subset)
    admission = _admission_summary(rows)
    date_only = _date_only_ab(date_report) if date_report else {}
    return {
        "arms": {
            arm: {
                **pick_metrics(metrics, arm),
                **(
                    {"preference": metrics["overall"].get(arm, {}).get("preference")}
                    if metrics["overall"].get(arm, {}).get("preference")
                    else {}
                ),
            }
            for arm in arms
        },
        "date_only_ab": date_only,
        "significance_vs_sparse": significance(rows),
        "f1_bootstrap_vs_sparse": (
            {arm: paired_f1_bootstrap(rows, baseline, arm) for arm in arms if arm != baseline}
            if baseline is not None
            else {}
        ),
        "f1_bootstrap_by_focus_type": _focus_f1(rows, arms, baseline),
        "baseline": baseline,
        "by_question_type": by_type,
        "significance_by_type": significance_by_type,
        "focus_tests": focus_tests(
            {"significance_by_type": significance_by_type, "by_question_type": by_type},
            date_only,
        ),
        "admission": admission,
    }
