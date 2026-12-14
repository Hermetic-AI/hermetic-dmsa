"""短板报告的 Markdown 渲染；数字只读报告字段，不做二次计算."""

from __future__ import annotations

from typing import Any

from benchmarks.vertical.shortboard_config import (
    BASELINE_ARM,
    DEFAULT_ARM,
    E2E_KEY,
    FOCUS_TYPE,
    QA_BASELINE_ARM,
    QA_DEFAULT_ARM,
)


def render_markdown(report: dict[str, Any]) -> str:
    """渲染短板报告；数字只来自报告字段，不做二次计算."""
    config = report["default_retrieval_config"]
    r5_pair = config["retrieval_r5"]
    e2e_pair = config[E2E_KEY]
    short = report["shortboard"]
    lines = [
        "# single-session-preference 短板与默认检索配置（单独报告）",
        "",
        f"> {report['metric_scope']}；数字全部来自既有落盘产物，未重跑模型。",
        "",
        "## 默认检索配置：hybrid",
        "",
        f"检索 R@5：{BASELINE_ARM}={r5_pair[BASELINE_ARM]} → "
        f"{DEFAULT_ARM}={r5_pair[DEFAULT_ARM]}（Δ={r5_pair['delta_pp']}pp）。",
        f"端到端问答：{QA_BASELINE_ARM}={e2e_pair[QA_BASELINE_ARM]} → "
        f"{QA_DEFAULT_ARM}={e2e_pair[QA_DEFAULT_ARM]}（Δ={e2e_pair['delta_pp']}pp）。",
        f"配对 McNemar p={config['paired_mcnemar_p']}，"
        f"counts={config.get('paired_counts')}。",
        "",
        "## 分题型 R@5 与 e2e",
        "",
        "| Type | R@5 sparse | R@5 hybrid | Δpp | e2e sparse | e2e hybrid | Δpp | paired p |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for question_type in report["per_type_retrieval_r5"]:
        r5 = report["per_type_retrieval_r5"][question_type]
        e2e = report["per_type_end_to_end_accuracy"].get(question_type, {})
        paired = report["per_type_paired_mcnemar"].get(question_type, {})
        lines.append(
            f"| {question_type} | {r5.get(BASELINE_ARM)} | {r5.get(DEFAULT_ARM)} | "
            f"{r5.get('delta_pp')} | {e2e.get(QA_BASELINE_ARM)} | "
            f"{e2e.get(QA_DEFAULT_ARM)} | {e2e.get('delta_pp')} | "
            f"{paired.get('mcnemar_p_exact_two_sided')} |"
        )
    lines.extend(
        [
            "",
            f"## 短板：{FOCUS_TYPE}",
            "",
            f"status={short['status']}。",
            f"R@5：{short['retrieval_r5'].get(BASELINE_ARM)} → "
            f"{short['retrieval_r5'].get(DEFAULT_ARM)}，"
            f"距最佳题型差 {short['r5_gap_to_best_type_pp']}pp。",
            f"e2e：{short[E2E_KEY].get(QA_BASELINE_ARM)} → "
            f"{short[E2E_KEY].get(QA_DEFAULT_ARM)}，"
            f"距最佳题型差 {short['e2e_gap_to_best_type_pp']}pp；"
            f"配对 McNemar p={short['paired_mcnemar_p']}。",
        ]
    )
    preference = short.get("preference") or {}
    sparse_pref = preference.get(QA_BASELINE_ARM, {})
    hybrid_pref = preference.get(QA_DEFAULT_ARM, {})
    if sparse_pref or hybrid_pref:
        lines.append("")
        lines.append(f"{short['note']}")
        lines.append(
            f"prefer_hit_rate：{QA_BASELINE_ARM}={sparse_pref.get('prefer_hit_rate')} → "
            f"{QA_DEFAULT_ARM}={hybrid_pref.get('prefer_hit_rate')}"
            f"（n={hybrid_pref.get('task_count')}）；"
            f"prefer_hit_rate_scorable_only="
            f"{sparse_pref.get('prefer_hit_rate_scorable_only')} → "
            f"{hybrid_pref.get('prefer_hit_rate_scorable_only')}；"
            f"avoid_violation_rate={sparse_pref.get('avoid_violation_rate')} → "
            f"{hybrid_pref.get('avoid_violation_rate')}。"
        )
    return "\n".join(lines) + "\n"
