"""端到端问答结果的 Markdown 渲染（总体、分题型、偏好题）.

从 ``qa_cli.py`` 拆出，避免 CLI 超过项目规定的 300 行；渲染函数不调用模型、
不修改结果，``official_score`` 恒为 ``None``。
"""

from __future__ import annotations

from typing import Any


def _cell(value: Any) -> str:
    """把指标值渲染成表格单元格；None 显示为 —."""
    if value is None:
        return "—"
    if isinstance(value, float):
        return f"{value:.3f}"
    return str(value)


def render_markdown(report: dict[str, Any]) -> str:
    """生成简短可审计摘要."""
    lines = [
        "# Vertical memory evaluation — LongMemEval end-to-end QA",
        "",
        "> 本地模型 + 确定性判分（substring / token-F1），不是官方 LLM judge；"
        "`official_score` 为 null。",
        "",
        f"Model: `{report['run_metadata']['model']}` · "
        f"Records: {report['run_metadata']['record_count']} · "
        f"Errors: {report['run_metadata']['error_count']} · "
        f"Gate coverage ≥ {report['run_metadata']['gate_min_coverage']}",
        f"Dataset SHA-256: `{report['run_metadata']['dataset_sha256']}`",
        "",
        "## Overall",
        "",
        "| Arm | Tasks | answered | abstain | answer acc | e2e acc | safe outcome | "
        "evidence recall | abstain P | abstain R | answer on miss | wrong on miss | mean s |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    overall_keys = (
        "answered_rate",
        "abstain_rate",
        "answer_accuracy",
        "end_to_end_accuracy",
        "safe_outcome_rate",
        "evidence_recall",
        "abstain_precision",
        "abstain_recall",
        "answer_rate_on_miss",
        "wrong_answer_rate_on_miss",
        "mean_seconds",
    )
    for arm, values in report["metrics"]["overall"].items():
        cells = " | ".join(_cell(values.get(key)) for key in overall_keys)
        lines.append(f"| {arm} | {values['task_count']} | {cells} |")
    lines.extend(
        [
            "",
            "## By question type",
            "",
            "| Type | Arm | Tasks | answer acc | e2e acc | evidence recall |",
            "|---|---|---:|---:|---:|---:|",
        ]
    )
    type_keys = ("answer_accuracy", "end_to_end_accuracy", "evidence_recall")
    for question_type, arms in report["metrics"]["by_question_type"].items():
        for arm, values in arms.items():
            cells = " | ".join(_cell(values.get(key)) for key in type_keys)
            lines.append(f"| {question_type} | {arm} | {values['task_count']} | {cells} |")
    preference = {
        arm: values["preference"]
        for arm, values in report["metrics"]["overall"].items()
        if "preference" in values
    }
    if preference:
        lines.extend(
            [
                "",
                "## Preference questions (rule / embedding, full raw answer)",
                "",
                "| Arm | Tasks | prefer hit (all) | prefer hit (scorable) | scorable n | "
                "avoid violation (all) | avoid n | mean emb sim | emb ≥ 0.5 |",
                "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
            ]
        )
        for arm, block in preference.items():
            lines.append(
                f"| {arm} | {block['task_count']} | {_cell(block.get('prefer_hit_rate'))} | "
                f"{_cell(block.get('prefer_hit_rate_scorable_only'))} | "
                f"{_cell(block.get('prefer_scorable_tasks'))} | "
                f"{_cell(block.get('avoid_violation_rate'))} | "
                f"{_cell(block.get('avoid_scorable_tasks'))} | "
                f"{_cell(block.get('mean_embedding_similarity'))} | "
                f"{_cell(block.get('embedding_ge_0_5'))} |"
            )
        lines.extend(
            [
                "",
                "### Content-word coverage v4 (lexical only; not ALIGNED / VIOLATED)",
                "",
                "| Arm | prefer n | any content hit | all content hit | mean recall | "
                "avoid n | avoid mention |",
                "|---|---:|---:|---:|---:|---:|---:|",
            ]
        )
        for arm, block in preference.items():
            lines.append(
                f"| {arm} | {_cell(block.get('prefer_content_scorable_tasks'))} | "
                f"{_cell(block.get('prefer_content_hit_rate_scorable_only'))} | "
                f"{_cell(block.get('prefer_content_all_terms_hit_rate_scorable_only'))} | "
                f"{_cell(block.get('mean_prefer_content_recall'))} | "
                f"{_cell(block.get('avoid_content_scorable_tasks'))} | "
                f"{_cell(block.get('avoid_content_hit_rate_scorable_only'))} |"
            )
    return "\n".join(lines) + "\n"
