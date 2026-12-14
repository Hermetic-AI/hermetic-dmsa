"""最终汇总：从 QA 行按已保存阈值重建门反事实指标."""

from __future__ import annotations

from typing import Any

from benchmarks.vertical.gate_sweep import DEFAULT_THRESHOLDS, sweep_rows
from benchmarks.vertical.qa_metrics import aggregate

SCORE_GATE_KEYS = (
    "task_count",
    "abstain_rate",
    "end_to_end_accuracy",
    "safe_outcome_rate",
    "abstain_precision",
    "abstain_recall",
    "answer_rate_on_miss",
    "wrong_answer_rate_on_miss",
    "evidence_miss_cases",
    "correct_answer_on_miss",
    "correct_answer_on_hit",
)


def gate_metrics_from_qa(
    qa_v2: dict[str, Any], arms: list[str], gate_sweep: dict[str, Any]
) -> dict[str, Any]:
    """优先从当前 rows 重算，确保新增指标和 UNKNOWN 偏好口径生效."""
    required = {"sparse_evidence_dated", "sparse_evidence_gated"}
    if not qa_v2.get("rows") or not required <= set(arms):
        overall = gate_sweep.get("metrics", {}).get("overall", {})
        return overall if isinstance(overall, dict) else {}
    stored = gate_sweep.get("run_metadata", {}).get("thresholds")
    thresholds = (
        tuple(float(item) for item in stored)
        if isinstance(stored, list) and stored
        else DEFAULT_THRESHOLDS
    )
    rows, arm_names = sweep_rows(
        qa_v2["rows"],
        thresholds,
        include_oracle=bool(gate_sweep.get("run_metadata", {}).get("oracle_included")),
    )
    overall = aggregate(rows, arm_names).get("overall", {})
    return overall if isinstance(overall, dict) else {}


def score_gate_evidence(report: dict[str, Any] | None) -> dict[str, Any]:
    """压缩分数门端到端结果；无报告时不生成伪操作点."""
    if not report:
        return {}
    overall = report.get("metrics", {}).get("overall", {})
    if not isinstance(overall, dict):
        return {}
    return {
        "threshold": report.get("run_metadata", {}).get("score_threshold"),
        "threshold_source": report.get("run_metadata", {}).get("score_threshold_source"),
        "source_arm": report.get("run_metadata", {}).get("source_arm"),
        "counterfactual": True,
        "arms": {
            name: {key: values.get(key) for key in SCORE_GATE_KEYS}
            for name, values in overall.items()
            if isinstance(values, dict)
        },
    }
