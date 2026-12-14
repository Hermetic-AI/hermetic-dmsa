"""最终汇总中的检索门 + 模型 UNKNOWN 组合结果压缩与渲染."""

from __future__ import annotations

from typing import Any

GATE_FIELDS = (
    "task_count",
    "abstain_cases",
    "abstain_rate",
    "end_to_end_accuracy",
    "safe_outcome_rate",
    "answer_accuracy",
    "mean_f1",
    "abstain_precision",
    "abstain_recall",
    "answer_rate_on_miss",
    "wrong_answer_rate_on_miss",
    "substantive_answer_on_miss",
    "substantive_answer_rate_on_miss",
    "wrong_substantive_on_miss",
    "wrong_substantive_rate_on_miss",
    "empty_on_miss",
    "uncredited_unknown_on_miss",
    "correct_answer_on_hit_lost",
    "correct_answer_on_miss_lost",
    "evidence_miss_cases",
    "evidence_hit_cases",
)
DEFAULT_GATES = (
    "saved_answers",
    "model_unknown",
    "coverage_gate",
    "coverage_or_model",
    "score_gate",
    "score_or_model",
    "coverage_and_model",
    "score_and_model",
    "all_or",
)


def combination_summary(report: dict[str, Any] | None) -> dict[str, Any]:
    """保留每个模型的关键门指标；完整逐题决策不进入汇总."""
    if not report:
        return {}
    models = []
    for model in report.get("models", []):
        gates = model.get("gates") or {}
        models.append(
            {
                "label": model.get("label"),
                "model": model.get("model"),
                "system_delivery": model.get("system_delivery"),
                "system_prompt_sha256": model.get("system_prompt_sha256"),
                "stop_at_newline": model.get("stop_at_newline"),
                "max_tokens": model.get("max_tokens"),
                "num_ctx": model.get("num_ctx"),
                "record_count": model.get("record_count"),
                "error_count": model.get("error_count"),
                "signal_overlap": model.get("signal_overlap"),
                "gates": {
                    name: {key: values.get(key) for key in GATE_FIELDS if key in values}
                    for name, values in gates.items()
                    if isinstance(values, dict)
                },
            }
        )
    return {
        "source_arm": report.get("source_arm"),
        "dump_arm": report.get("dump_arm"),
        "coverage_threshold": report.get("coverage_threshold"),
        "score_threshold": report.get("score_threshold"),
        "coverage_source": report.get("coverage_source"),
        "evidence_sha256": report.get("evidence_sha256"),
        "same_evidence_sha256": report.get("same_evidence_sha256"),
        "same_question_ids": report.get("same_question_ids"),
        "same_system_prompt_sha256": report.get("same_system_prompt_sha256"),
        "same_stop_at_newline": report.get("same_stop_at_newline"),
        "selection_warning": report.get("selection_warning"),
        "models": models,
    }


def combination_markdown(block: dict[str, Any]) -> list[str]:
    """渲染每个模型的主要组合门，并明确空回答和 UNKNOWN 口径."""
    if not block:
        return []
    lines = [
        "",
        "### Retrieval gate + model UNKNOWN combinations "
        f"({block.get('source_arm')}, coverage<{block.get('coverage_threshold')}, "
        f"top1<{block.get('score_threshold')})",
        "",
        "| Label | Gate | Abstain n | e2e | safe | substantive miss | wrong substantive | "
        "empty miss | uncredited UNKNOWN miss | P/R | correct hit lost |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for model in block.get("models", []):
        gates = model.get("gates") or {}
        for name in DEFAULT_GATES:
            values = gates.get(name)
            if not values:
                continue
            lines.append(
                f"| {model.get('label')} | {name} | {values.get('abstain_cases')} | "
                f"{values.get('end_to_end_accuracy')} | {values.get('safe_outcome_rate')} | "
                f"{values.get('substantive_answer_on_miss')} | "
                f"{values.get('wrong_substantive_on_miss')} | "
                f"{values.get('empty_on_miss')} | "
                f"{values.get('uncredited_unknown_on_miss')} | "
                f"{values.get('abstain_precision')} / {values.get('abstain_recall')} | "
                f"{values.get('correct_answer_on_hit_lost')} |"
            )
        overlap = model.get("signal_overlap") or {}
        lines.append(
            f"overlap {model.get('label')}: UNKNOWN={overlap.get('unknown_cases')}, "
            f"coverage={overlap.get('coverage_flag_cases')}, "
            f"score={overlap.get('score_flag_cases')}, "
            f"coverage∩UNKNOWN={overlap.get('coverage_and_unknown_cases')}, "
            f"score∩UNKNOWN={overlap.get('score_and_unknown_cases')}; "
            f"on-miss={overlap.get('on_miss')}."
        )
    lines.append(
        f"same-evidence-SHA={block.get('same_evidence_sha256')}, "
        f"same-question-ids={block.get('same_question_ids')}, "
        f"same-system-SHA={block.get('same_system_prompt_sha256')}, "
        f"same-stop-newline={block.get('same_stop_at_newline')}. "
        "反事实复用已保存回答，不是每阈值重新生成；substantive 排除空 raw 与首行 UNKNOWN。"
    )
    lines.append(str(block.get("selection_warning") or ""))
    return lines


def combination_remaining(block: dict[str, Any], max_models: int = 4) -> str:
    """生成目标 2 的组合门结论；无报告时返回空字符串."""
    models = block.get("models") or []
    if not models:
        return ""
    parts: list[str] = []
    for model in models[:max_models]:
        gates = model.get("gates") or {}
        cov = gates.get("coverage_or_model") or {}
        score = gates.get("score_or_model") or {}
        parts.append(
            f"{model.get('label')}: coverage+UNKNOWN 未命中实质作答 "
            f"{cov.get('substantive_answer_on_miss')}、e2e={cov.get('end_to_end_accuracy')}；"
            f"score+UNKNOWN 未命中实质作答 {score.get('substantive_answer_on_miss')}、"
            f"e2e={score.get('end_to_end_accuracy')}"
        )
    return "；".join(parts) + "。"


def sparse_combination_remaining(block: dict[str, Any]) -> str:
    """单独概述 strict-embedded 的 sparse 组合，避免与 Qwen 数字混合."""
    for model in block.get("models") or []:
        if "strict" not in str(model.get("label")):
            continue
        gates = model.get("gates") or {}
        cov = gates.get("coverage_or_model") or {}
        both = gates.get("all_or") or {}
        return (
            "sparse strict-embedded 再加覆盖度门：未命中实质作答 "
            f"{cov.get('substantive_answer_on_miss')}、e2e={cov.get('end_to_end_accuracy')}、"
            f"正确 hit 答案损失={cov.get('correct_answer_on_hit_lost')}；"
            f"coverage+score+UNKNOWN 全 OR：未命中实质作答 "
            f"{both.get('substantive_answer_on_miss')}、e2e={both.get('end_to_end_accuracy')}、"
            f"正确 hit 答案损失={both.get('correct_answer_on_hit_lost')}。"
        )
    return ""
