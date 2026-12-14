"""最终汇总中的偏好信号与弃答门反事实表."""

from __future__ import annotations

from typing import Any


def _preference_cells(block: dict[str, Any]) -> str:
    """渲染偏好指标单元格（不含臂名与首尾竖线）."""
    return (
        f"{block.get('prefer_hit_rate')} | {block.get('prefer_hit_rate_scorable_only')} | "
        f"{block.get('prefer_all_entities_hit_rate_scorable_only')} | "
        f"{block.get('mean_prefer_entity_recall')} | "
        f"{block.get('rule_binary_scorable_tasks')} | "
        f"{block.get('embedding_scorable_tasks', 0)} / {block.get('embedding_coverage')} | "
        f"{block.get('mean_embedding_similarity')}"
    )


def _preference_arms(summary: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    """收集各 QA 报告中的偏好块，保持臂名与来源一致."""
    rows = [
        (arm, values["preference"])
        for arm, values in summary["qa_v2"].items()
        if values.get("preference")
    ]
    qwen_pref = (summary.get("qwen3_tei", {}).get("hybrid_qa") or {}).get("preference")
    if qwen_pref:
        rows.append(("qwen3_hybrid_evidence", qwen_pref))
    return rows


def _content_table(rows: list[tuple[str, dict[str, Any]]]) -> list[str]:
    """渲染 v4 内容词覆盖；明确它不是语义遵循率或雷区违规率."""
    lines = [
        "",
        "### Content-word lexical coverage (rule v4, not semantic verdict)",
        "",
        "| Arm | prefer n | any term hit | all terms hit | mean recall | "
        "avoid n | avoid term mention |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for arm, block in rows:
        lines.append(
            f"| {arm} | {block.get('prefer_content_scorable_tasks')} | "
            f"{block.get('prefer_content_hit_rate_scorable_only')} | "
            f"{block.get('prefer_content_all_terms_hit_rate_scorable_only')} | "
            f"{block.get('mean_prefer_content_recall')} | "
            f"{block.get('avoid_content_scorable_tasks')} | "
            f"{block.get('avoid_content_hit_rate_scorable_only')} |"
        )
    return lines


def preference_and_gate_sections(summary: dict[str, Any]) -> list[str]:
    """渲染完整输出口径的偏好信号与弃答门反事实."""
    lines = ["", "## Preference signals (full raw answer)", ""]
    lines.append(
        "| Arm | hit all | hit scorable | all entities | mean entity recall | "
        "rule n | emb n / coverage | mean emb sim |"
    )
    lines.append("|---|---:|---:|---:|---:|---:|---:|---:|")
    preference_rows = _preference_arms(summary)
    for arm, block in preference_rows:
        lines.append(f"| {arm} | {_preference_cells(block)} |")
    lines.extend(_content_table(preference_rows))
    lines.extend(
        [
            "",
            "## Gate counterfactual (dated answers, 500 tasks)",
            "",
            "| Gate | abstain | e2e acc | safe outcome | abstain P | abstain R | "
            "answer on miss | wrong on miss (proxy) |",
            "|---|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for arm, values in summary["gate_sweep"].items():
        lines.append(
            f"| {arm} | {values.get('abstain_rate')} | "
            f"{values.get('end_to_end_accuracy')} | "
            f"{values.get('safe_outcome_rate')} | "
            f"{values.get('abstain_precision')} | "
            f"{values.get('abstain_recall')} | "
            f"{values.get('answer_rate_on_miss')} | "
            f"{values.get('wrong_answer_rate_on_miss')} |"
        )
    score_gate_blocks = (
        ("plain sparse", summary.get("score_gate_e2e") or {}),
        ("Qwen hybrid", summary.get("qwen_score_gate_e2e") or {}),
    )
    for label, score_gates in score_gate_blocks:
        if not score_gates:
            continue
        lines.extend(
            [
                "",
                f"### Score gates on {label} answers (counterfactual)",
                "",
                "| Gate | abstain | e2e acc | safe outcome | abstain P/R | "
                "answer on miss | wrong on miss |",
                "|---|---:|---:|---:|---:|---:|---:|",
            ]
        )
        for arm, values in score_gates.get("arms", {}).items():
            lines.append(
                f"| {arm} | {values.get('abstain_rate')} | "
                f"{values.get('end_to_end_accuracy')} | "
                f"{values.get('safe_outcome_rate')} | "
                f"{values.get('abstain_precision')} / {values.get('abstain_recall')} | "
                f"{values.get('answer_rate_on_miss')} | "
                f"{values.get('wrong_answer_rate_on_miss')} |"
            )
    lines.append(
        "\n> safe outcome = 答对，或在 QA 实际提供的 top-5 切片未覆盖 gold 会话时"
        "正确弃答；它不是官方准确率，也不与 e2e accuracy 混称。"
    )
    lines.append(
        "> prefer_hit 仅表示抽到的实体词出现，不等于完整满足偏好；"
        "prefer_all_entities_hit / mean_prefer_entity_recall 提供更严格的规则口径。"
    )
    lines.append(
        "> v4 content recall 只覆盖去掉模板元话语后的 gold 内容词；词形归一会丢失"
        "否定/极性，avoid content mention 不等于违规，all terms hit 也不等于 ALIGNED。"
    )
    return lines
