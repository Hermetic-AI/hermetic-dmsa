"""最终汇总选取的指标字段；缺失字段保留为缺省而不是伪造成 0."""

from __future__ import annotations

from typing import Any

METRIC_KEYS = (
    "task_count",
    "answered_rate",
    "abstain_rate",
    "answer_accuracy",
    "end_to_end_accuracy",
    "mean_f1",
    "evidence_recall",
    "abstain_precision",
    "abstain_recall",
    "answer_rate_on_miss",
    "wrong_answer_rate_on_miss",
    "fabrication_rate_on_miss",
    "evidence_miss_cases",
    "correct_abstain_on_miss",
    "false_abstain_on_hit",
    "answered_on_miss",
    "correct_answer_on_miss",
    "correct_answer_on_hit",
    "correct_abstain_and_answer",
    "safe_outcome_rate",
)
PREFERENCE_KEYS = (
    "task_count",
    "prefer_hit_rate",
    "prefer_hit_rate_scorable_only",
    "prefer_all_entities_hit_tasks",
    "prefer_all_entities_hit_rate_scorable_only",
    "mean_prefer_entity_recall",
    "prefer_content_scorable_tasks",
    "avoid_content_scorable_tasks",
    "rule_content_scorable_tasks",
    "prefer_content_hit_rate_scorable_only",
    "prefer_content_all_terms_hit_tasks",
    "prefer_content_all_terms_hit_rate_scorable_only",
    "mean_prefer_content_recall",
    "avoid_content_hit_rate_scorable_only",
    "avoid_violation_rate",
    "avoid_violation_rate_scorable_only",
    "prefer_scorable_tasks",
    "avoid_scorable_tasks",
    "rule_binary_scorable_tasks",
    "embedding_scorable_tasks",
    "embedding_coverage",
    "combined_scorable_tasks",
    "combined_scorable_rate",
    "mean_embedding_similarity",
    "embedding_ge_0_5",
    "judge_verdicts_unverified",
)


def pick_metrics(metrics: dict[str, Any], arm: str) -> dict[str, Any]:
    """从 ``{"overall": {arm: ...}}`` 中提取关键指标，缺失字段不补零."""
    values = metrics.get("overall", {}).get(arm, {})
    return {key: values.get(key) for key in METRIC_KEYS if key in values}


def model_entries(report: dict[str, Any]) -> list[dict[str, Any]]:
    """把模型对照报告压成一行一个模型的关键指标."""
    entries: list[dict[str, Any]] = []
    for run in report.get("runs", []):
        metrics = run.get("metrics", {})
        arm = next(iter(metrics.get("overall", {})), "")
        values = metrics.get("overall", {}).get(arm, {})
        entry = {
            "label": run.get("spec", {}).get("label"),
            "model": run.get("spec", {}).get("model"),
            "records": run.get("record_count"),
            "error_count": run.get("error_count"),
            "force_answer": run.get("force_answer"),
            "prompt_mode": run.get("prompt_mode", run.get("spec", {}).get("prompt_mode")),
            "embed_system_in_prompt": bool(run.get("embed_system_in_prompt")),
            "send_system_role": run.get("send_system_role"),
            "system_delivery": run.get("system_delivery"),
            "stop_at_newline": run.get("stop_at_newline"),
            "system_prompt_sha256": run.get("system_prompt_sha256"),
            **pick_metrics(metrics, arm),
        }
        if values.get("preference"):
            entry["preference"] = {
                key: values["preference"].get(key)
                for key in PREFERENCE_KEYS
                if key in values["preference"]
            }
        if metrics.get("by_question_type"):
            entry["by_question_type"] = metrics["by_question_type"]
        entries.append(entry)
    return entries
