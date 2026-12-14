"""最终汇总中的 QA 指标提取与 sparse/hybrid 配对."""

from __future__ import annotations

from typing import Any

from benchmarks.vertical.final_summary_metrics import PREFERENCE_KEYS, pick_metrics
from benchmarks.vertical.qa_metrics import aggregate
from benchmarks.vertical.qa_stats import paired_binary
from benchmarks.vertical.scoring import refresh_preference_rules


def qa_summary(qa_v2: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """从 rows 重算 QA 与偏好指标，避免旧报告停留在首行口径."""
    refresh_preference_rules(qa_v2.get("rows", []))
    arms = tuple(qa_v2.get("run_metadata", {}).get("arms", []))
    metrics = aggregate(qa_v2.get("rows", []), arms)["overall"]
    result: dict[str, Any] = {}
    for arm in arms:
        values = metrics.get(arm, {})
        result[arm] = pick_metrics({"overall": metrics}, arm)
        if values.get("preference"):
            result[arm]["preference"] = {
                key: values["preference"].get(key)
                for key in PREFERENCE_KEYS
                if key in values["preference"]
            }
    return result, list(arms)


def hybrid_qa_values(hybrid_qa: dict[str, Any]) -> tuple[dict[str, Any], str]:
    """提取首个 hybrid run 的臂名与关键指标，缺失时保留空字典."""
    run = (hybrid_qa.get("runs") or [{}])[0]
    metrics = run.get("metrics", {})
    arm = next(iter(metrics.get("overall", {})), "hybrid_evidence")
    return pick_metrics(metrics, arm), arm


def qa_overview_markdown(summary: dict[str, Any]) -> list[str]:
    """渲染检索、QA 主表和 hybrid/sparse 配对摘要."""
    lines = [
        "# Vertical evaluation — final summary",
        "",
        f"> {summary['scope']}；`official_score: null`。",
        "",
        "## Retrieval (500 tasks)",
        "",
        "| Arm | R@1 | R@5 | all gold@5 | MRR |",
        "|---|---:|---:|---:|---:|",
    ]
    for arm, values in summary["retrieval"].items():
        lines.append(
            f"| {arm} | {values.get('recall_any@1')} | {values.get('recall_any@5')} | "
            f"{values.get('recall_all@5')} | {values.get('mrr')} |"
        )
    lines.extend(
        [
            "",
            "### R@5 by question type",
            "",
            "| Type | " + " | ".join(summary["retrieval"]) + " |",
            "|---|" + "---:|" * len(summary["retrieval"]),
        ]
    )
    for question_type, values in summary["retrieval_by_type_r5"].items():
        cells = " | ".join(str(values.get(arm)) for arm in summary["retrieval"])
        lines.append(f"| {question_type} | {cells} |")
    lines.extend(
        [
            "",
            "## End-to-end QA",
            "",
            "| Run | answered | answer acc | e2e acc |",
            "|---|---:|---:|---:|",
        ]
    )
    for arm, values in summary["qa_v2"].items():
        lines.append(
            f"| {arm} | {values.get('answered_rate')} | "
            f"{values.get('answer_accuracy')} | {values.get('end_to_end_accuracy')} |"
        )
    hybrid = summary["hybrid_qa"]
    lines.append(
        f"| hybrid_evidence | {hybrid.get('answered_rate')} | "
        f"{hybrid.get('answer_accuracy')} | {hybrid.get('end_to_end_accuracy')} |"
    )
    sig = summary["hybrid_vs_sparse_mcnemar"]
    lines.extend(
        [
            "",
            f"hybrid vs sparse paired: sparse-only={sig['base_only_success']}, "
            f"hybrid-only={sig['arm_only_success']}, "
            f"McNemar p={sig['mcnemar_p_exact_two_sided']}.",
        ]
    )
    return lines


def hybrid_vs_sparse_pair(
    qa_v2: dict[str, Any], hybrid_qa: dict[str, Any], hybrid_arm: str
) -> dict[str, Any]:
    """按 question_id 对齐 sparse 与 hybrid；只比较共有题."""
    run = (hybrid_qa.get("runs") or [{}])[0]
    base_rows = {row["question_id"]: row for row in qa_v2.get("rows", [])}
    paired: list[dict[str, Any]] = []
    for row in run.get("rows", []):
        base = base_rows.get(row["question_id"])
        if not base or hybrid_arm not in row.get("arms", {}):
            continue
        if "sparse_evidence" not in base.get("arms", {}):
            continue
        paired.append(
            {
                "question_type": base["question_type"],
                "arms": {
                    "sparse_evidence": base["arms"]["sparse_evidence"],
                    hybrid_arm: row["arms"][hybrid_arm],
                },
            }
        )
    return paired_binary(paired, "sparse_evidence", hybrid_arm, "substring")
