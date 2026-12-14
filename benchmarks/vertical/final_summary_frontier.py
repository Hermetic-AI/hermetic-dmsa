"""最终汇总中的分数门前沿压缩与 Markdown 渲染."""

from __future__ import annotations

from typing import Any

FRONTIER_POINT_KEYS = (
    "threshold",
    "abstain_cases",
    "abstain_rate",
    "end_to_end_accuracy",
    "safe_outcome_rate",
    "answer_rate_on_miss",
    "wrong_answer_rate_on_miss",
    "abstain_precision",
    "abstain_recall",
    "false_abstain_on_hit",
    "correct_answer_on_hit_lost",
    "correct_answer_on_miss_lost",
    "answered_on_miss",
    "wrong_on_miss",
)


def frontier_summary(report: dict[str, Any] | None) -> dict[str, Any]:
    """只保留关键工作点，完整阈值序列仍在原 frontier artifact."""
    if not report:
        return {}
    result = {
        "source_arm": report.get("source_arm"),
        "cases": report.get("cases"),
        "selection_warning": report.get("selection_warning"),
        "full_point_count": len(report.get("points") or []),
    }
    for key in (
        "baseline",
        "first_zero_wrong_on_miss",
        "first_zero_answer_on_miss",
        "max_safe_outcome",
        "oracle_all_miss_NOT_DEPLOYABLE",
        "oracle_wrong_on_miss_only_NOT_DEPLOYABLE",
    ):
        value = report.get(key)
        if isinstance(value, dict):
            result[key] = {
                field: value.get(field)
                for field in (*FRONTIER_POINT_KEYS, "mode", "deployable", "blocked_cases", "note")
                if field in value
            }
    return result


def gate_remaining(frontier_zero: dict[str, Any], combination: str = "") -> str:
    """生成目标 2 的限制说明；有精确前沿时写入零作答代价."""
    sparse = frontier_zero.get("sparse") or {}
    hybrid = frontier_zero.get("qwen_hybrid") or {}
    exact = ""
    if sparse:
        exact += (
            f"精确阈值前沿：sparse 零未命中作答需弃答 {sparse.get('abstain_cases')}/500、"
            f"e2e={sparse.get('end_to_end_accuracy')}；"
        )
    if hybrid:
        exact += (
            f"Qwen hybrid 需弃答 {hybrid.get('abstain_cases')}/500、"
            f"e2e={hybrid.get('end_to_end_accuracy')}。"
        )
    return (
        "门已接入评测 qa_runner；仓库没有内置回答 Agent，MCP 只返回证据，"
        "外部生产 Agent 的强制 UNKNOWN 需各集成另行接入。coverage 与 top1 分数门"
        "单独使用时未找到同时保持 e2e 并把未命中错误代理降为 0 的可部署点；"
        "sparse strict+coverage+score 全 OR 的反事实组合已把未命中实质错误降为 0，"
        "但 e2e=0.072 且损失 33 个正确 hit 答案，不能称为保持准确率的部署方案；"
        f"native floor 门几乎不触发。{exact}"
        "strict-embedded 提示在 500 题上把未命中作答降到 18/147，但未归零，"
        "且误弃 197 个 hit；它是提示层对照，不等同于规则门或人工编造率审计。"
        f"{combination}"
        "dmsa-eval-qwen3:4b 的 prompt-only Modelfile 会丢弃 system role；"
        "其旧默认/强制/先验结果不能解释为指令遵循对照。"
        "oracle 不可部署；也没有人工事实性编造审计。"
    )


def _threshold_text(value: Any) -> str:
    """紧凑显示阈值；None 表示无分数门，具体浮点边界保留在 JSON."""
    return "none" if value is None else f"{float(value):.6g}"


def frontier_markdown(block: dict[str, Any]) -> list[str]:
    """渲染零未命中错误/作答的代价与不可部署 oracle."""
    if not block:
        return []
    lines = [
        "",
        f"### Exact top-1 score frontier: {block.get('source_arm')} "
        f"({block.get('cases')} tasks, {block.get('full_point_count')} points)",
        "",
        "| Point | threshold | abstain n | e2e | safe | answer on miss | wrong on miss | "
        "false abstain hit | correct hit lost |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    labels = (
        ("baseline", "baseline"),
        ("first_zero_wrong_on_miss", "first zero wrong-on-miss"),
        ("first_zero_answer_on_miss", "first zero answer-on-miss"),
        ("max_safe_outcome", "max safe outcome (post-hoc)"),
    )
    for key, label in labels:
        point = block.get(key)
        if not point:
            continue
        lines.append(
            f"| {label} | {_threshold_text(point.get('threshold'))} | "
            f"{point.get('abstain_cases')} | "
            f"{point.get('end_to_end_accuracy')} | {point.get('safe_outcome_rate')} | "
            f"{point.get('answer_rate_on_miss')} | "
            f"{point.get('wrong_answer_rate_on_miss')} | "
            f"{point.get('false_abstain_on_hit')} | "
            f"{point.get('correct_answer_on_hit_lost')} |"
        )
    for key in ("oracle_all_miss_NOT_DEPLOYABLE", "oracle_wrong_on_miss_only_NOT_DEPLOYABLE"):
        point = block.get(key)
        if point:
            lines.append(
                f"\n{key}: blocked={point.get('blocked_cases')}, "
                f"e2e={point.get('end_to_end_accuracy')}, "
                f"safe={point.get('safe_outcome_rate')}; {point.get('note')}."
            )
    lines.append(str(block.get("selection_warning") or ""))
    return lines
