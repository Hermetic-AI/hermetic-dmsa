"""强制作答模型的逐题配对比较，分离回答模型与记忆证据贡献."""

from __future__ import annotations

from typing import Any

from benchmarks.vertical.final_summary_evidence import collect_evidence_splits
from benchmarks.vertical.final_summary_metrics import model_entries
from benchmarks.vertical.qa_stats import paired_binary


def build_model_evidence(
    model_compare: dict[str, Any],
    forced_compare: dict[str, Any],
    extra_compares: list[dict[str, Any]],
    recall_by_question: dict[str, bool],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """汇总默认/强制模型表、同证据配对检验与证据命中分层."""
    models = model_entries(model_compare)
    forced_models = model_entries(forced_compare)
    for report in extra_compares:
        entries = model_entries(report)
        forced = [
            entry
            for entry in entries
            if entry.get("force_answer") or entry.get("prompt_mode") == "answer_anyway"
        ]
        forced_models.extend(forced)
        forced_labels = {entry.get("label") for entry in forced}
        models.extend(
            entry for entry in entries if entry.get("label") not in forced_labels
        )
    pairs = forced_pair_comparisons(forced_compare, extra_compares)
    splits = collect_evidence_splits(
        model_compare, forced_compare, extra_compares, recall_by_question
    )
    return models, forced_models, pairs, splits


def _pair_rows(
    baseline_rows: list[dict[str, Any]],
    arm_rows: list[dict[str, Any]],
    arm: str,
) -> list[dict[str, Any]]:
    """按 question_id 对齐两模型；只保留同臂都有结果的题."""
    baseline = {row["question_id"]: row for row in baseline_rows}
    paired: list[dict[str, Any]] = []
    for row in arm_rows:
        base = baseline.get(row["question_id"])
        if not base or arm not in row.get("arms", {}) or arm not in base.get("arms", {}):
            continue
        base_arm = next(iter(base["arms"]))
        paired.append(
            {
                "question_type": row["question_type"],
                "arms": {
                    "baseline": base["arms"][base_arm],
                    "candidate": row["arms"][arm],
                },
            }
        )
    return paired


def forced_pair_comparisons(
    forced_compare: dict[str, Any],
    extra_compares: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """以第一份 forced 报告的首个模型为基线，比较其余强制作答模型."""
    runs = list(forced_compare.get("runs", []))
    for report in extra_compares or []:
        runs.extend(report.get("runs", []))
    if len(runs) < 2:
        return []
    baseline_run = runs[0]
    baseline_rows = baseline_run.get("rows", [])
    baseline_label = baseline_run.get("spec", {}).get("label")
    reports = [forced_compare, *(extra_compares or [])]
    evidence_by_label = {
        run.get("spec", {}).get("label"): report.get("run_metadata", {}).get(
            "evidence_sha256"
        )
        for report in reports
        for run in report.get("runs", [])
    }
    baseline_sha = forced_compare.get("run_metadata", {}).get("evidence_sha256")
    results: list[dict[str, Any]] = []
    for run in runs[1:]:
        overall_metrics = run.get("metrics", {}).get("overall", {})
        arm = next(iter(overall_metrics), "sparse_evidence")
        rows = _pair_rows(baseline_rows, run.get("rows", []), arm)
        if not rows:
            continue
        by_type: dict[str, Any] = {}
        for question_type in sorted({row["question_type"] for row in rows}):
            subset = [row for row in rows if row["question_type"] == question_type]
            by_type[question_type] = paired_binary(
                subset, "baseline", "candidate", "substring"
            )
        candidate_values = overall_metrics.get(arm, {})
        baseline_arm = next(iter(baseline_run.get("metrics", {}).get("overall", {})), arm)
        baseline_values = baseline_run.get("metrics", {}).get("overall", {}).get(
            baseline_arm, {}
        )
        candidate_sha = evidence_by_label.get(run.get("spec", {}).get("label"))
        results.append(
            {
                "label": run.get("spec", {}).get("label"),
                "baseline": baseline_label,
                "baseline_evidence_sha256": baseline_sha,
                "candidate_evidence_sha256": candidate_sha,
                "same_evidence_sha256": bool(
                    baseline_sha and candidate_sha and baseline_sha == candidate_sha
                ),
                "paired_cases": len(rows),
                "accuracy_delta": round(
                    float(candidate_values.get("end_to_end_accuracy") or 0.0)
                    - float(baseline_values.get("end_to_end_accuracy") or 0.0),
                    4,
                ),
                "mean_f1_delta": round(
                    float(candidate_values.get("mean_f1") or 0.0)
                    - float(baseline_values.get("mean_f1") or 0.0),
                    4,
                ),
                "substring": paired_binary(rows, "baseline", "candidate", "substring"),
                "by_question_type": by_type,
            }
        )
    return results
