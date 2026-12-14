"""500 题 sparse 冻结证据上的 strict-embedded 提示汇总."""

from __future__ import annotations

from typing import Any

from benchmarks.vertical.final_summary_evidence import (
    model_evidence_splits,
    sparse_recall_from_qa,
)
from benchmarks.vertical.final_summary_metrics import model_entries
from benchmarks.vertical.qa_metrics import aggregate
from benchmarks.vertical.qa_stats import paired_binary


def strict_500_summary(
    report: dict[str, Any] | None, qa_v2: dict[str, Any]
) -> dict[str, Any]:
    """连接 QA 实际 top-5 命中标签并重算 500 题指标."""
    if not report or not report.get("runs"):
        return {}
    recall = sparse_recall_from_qa(qa_v2)
    models: list[dict[str, Any]] = []
    splits: list[dict[str, Any]] = []
    missing_labels = 0
    for run in report["runs"]:
        rows = run.get("rows", [])
        arms = tuple(sorted({arm for row in rows for arm in row.get("arms", {})}))
        for row in rows:
            for values in row.get("arms", {}).values():
                question_id = str(row.get("question_id"))
                if question_id in recall:
                    values["evidence_recall"] = recall[question_id]
                else:
                    missing_labels += 1
                    values["evidence_recall"] = None
        run["metrics"] = aggregate(rows, arms)
        models.extend(model_entries({"runs": [run]}))
        splits.extend(model_evidence_splits({"runs": [run]}, recall))
    return {
        "models": models,
        "evidence_splits": splits,
        "evidence_sha256": report.get("run_metadata", {}).get("evidence_sha256"),
        "missing_recall_labels": missing_labels,
        "source_arm": "sparse_evidence",
        "note": "500 题冻结证据重放；未命中指标是 gold-session 代理，不是人工编造率。",
    }


def strict_500_pair(
    baseline_report: dict[str, Any] | None,
    strict_report: dict[str, Any] | None,
) -> dict[str, Any]:
    """在相同 500 题证据上比较 forced-embedded 与 strict-embedded."""
    if not baseline_report or not strict_report:
        return {}
    if not baseline_report.get("runs") or not strict_report.get("runs"):
        return {}
    baseline = baseline_report["runs"][0]
    candidate = strict_report["runs"][0]
    base_arm = next(iter(baseline.get("metrics", {}).get("overall", {})), "")
    if not base_arm:
        base_arm = next(iter(baseline.get("rows", [{}])[0].get("arms", {})), "")
    candidate_arm = next(iter(candidate.get("metrics", {}).get("overall", {})), "")
    if not candidate_arm:
        candidate_arm = next(iter(candidate.get("rows", [{}])[0].get("arms", {})), "")
    base_by_id = {str(row["question_id"]): row for row in baseline.get("rows", [])}
    rows: list[dict[str, Any]] = []
    for row in candidate.get("rows", []):
        base = base_by_id.get(str(row["question_id"]))
        if not base or candidate_arm not in row.get("arms", {}):
            continue
        if base_arm not in base.get("arms", {}):
            continue
        rows.append(
            {
                "arms": {
                    "baseline": base["arms"][base_arm],
                    "candidate": row["arms"][candidate_arm],
                }
            }
        )
    return {
        "paired_cases": len(rows),
        "substring": paired_binary(rows, "baseline", "candidate", "substring"),
        "same_evidence_sha256": bool(
            baseline_report.get("run_metadata", {}).get("evidence_sha256")
            and baseline_report.get("run_metadata", {}).get("evidence_sha256")
            == strict_report.get("run_metadata", {}).get("evidence_sha256")
        ),
    }


def strict_500_markdown(block: dict[str, Any]) -> list[str]:
    """渲染 500 题提示门的风险/收益表."""
    if not block:
        return []
    lines = [
        "",
        "### Strict embedded UNKNOWN prompt on 500 frozen sparse tasks",
        "",
        "| Label | abstain | e2e acc | answer acc | answer on miss | wrong on miss | "
        "safe outcome | abstain P/R |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    splits = {item.get("label"): item for item in block.get("evidence_splits", [])}
    for model in block.get("models", []):
        item = splits.get(model.get("label"), {})
        gate = item.get("autonomous_abstention") or {}
        lines.append(
            f"| {model.get('label')} | {model.get('abstain_rate')} | "
            f"{model.get('end_to_end_accuracy')} | {model.get('answer_accuracy')} | "
            f"{model.get('answer_rate_on_miss')} | "
            f"{model.get('wrong_answer_rate_on_miss')} | "
            f"{model.get('safe_outcome_rate')} | "
            f"{gate.get('abstain_precision')} / {gate.get('abstain_recall')} |"
        )
    pair = block.get("pair_vs_forced_embedded") or {}
    if pair:
        test = pair.get("substring") or {}
        lines.append(
            f"paired vs forced-embedded: n={pair.get('paired_cases')}, "
            f"baseline-only={test.get('base_only_success')}, "
            f"strict-only={test.get('arm_only_success')}, "
            f"p={test.get('mcnemar_p_exact_two_sided')}, "
            f"same-evidence-SHA={pair.get('same_evidence_sha256')}."
        )
    lines.append(
        f"missing recall labels={block.get('missing_recall_labels')}; "
        "evidence-miss labels come from the original QA top-5 slices. "
        "This is a prompt experiment, not a deterministic retrieval gate."
    )
    return lines
