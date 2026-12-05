"""把本地自出题报告渲染成简短、可审计的 Markdown."""

from __future__ import annotations

from typing import Any


def render_markdown(report: dict[str, Any]) -> str:
    """把本地报告渲染成简短、可审计的 Markdown."""
    lines = [
        "# Coding Memory local self-generated evaluation",
        "",
        "> 本地合成任务与本地 pytest 判定，不是官方成绩，`official_score` 固定为 null。",
        "",
        f"Seed: `{report['seed']}`; 每任务最多尝试 `{report['max_attempts']}` 个补丁。",
        f"历史模式: `{report['history_mode']}`; 外部 Agent 驱动: `{report['agent_driven']}`。",
        "",
        "| Arm | Runs | Resolved | Answer present | Analogy present | Mean hits | Mean tokens |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for arm, values in report["summary"].items():
        overall = values["overall"]
        lines.append(
            f"| {arm} | {overall['runs']} | {overall['resolved_rate']} | "
            f"{overall['answer_present_rate']} | {overall['analogy_present_rate']} | "
            f"{overall['mean_hits']} | {overall['mean_evidence_tokens']} |"
        )
    lines.extend(
        [
            "",
            "| Arm | Noise | Resolved | Answer present | Analogy present | Mean hits |",
            "|---|---|---:|---:|---:|---:|",
        ]
    )
    for arm, values in report["summary"].items():
        for level, level_values in values["by_level"].items():
            lines.append(
                f"| {arm} | {level} | {level_values['resolved_rate']} | "
                f"{level_values['answer_present_rate']} | "
                f"{level_values['analogy_present_rate']} | {level_values['mean_hits']} |"
            )
    return "\n".join(lines) + "\n"
