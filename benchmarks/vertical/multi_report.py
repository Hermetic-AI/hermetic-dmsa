"""多数据集评测的汇总与 Markdown 渲染.

口径约定：
- ``answer_accuracy`` / ``end_to_end_accuracy`` 用确定性判分（substring / token-F1）；
- ``evidence_recall`` 只在**有会话级 gold** 的题上统计，无 gold 的数据集返回 ``None``，
  不写成 0；
- ``judge_accuracy`` 是本地模型 judge 的判定（未标定），只在已作答题上统计，
  ``UNPARSED`` / ``ABSTAINED`` 单列计数，不进准确率分母；
- ``mcq_accuracy`` 是选项字母精确匹配。
"""

from __future__ import annotations

from collections import Counter
from typing import Any


def _ratio(numerator: int, denominator: int) -> float | None:
    """安全比例；分母为 0 时返回 None."""
    return round(numerator / denominator, 4) if denominator else None


# 差旅域槽位级指标：只在带 travel 金标的题上统计，不可用题记 None。
TRAVEL_METRICS = (
    "travel_slot_hit_rate",
    "travel_svr_rate",
    "travel_delete_not_applied_rate",
    "travel_adoption_rate",
    "travel_ignored_rate",
    "travel_per_proxy_rate",
    "travel_exclusion_positive_mention_rate",
)


def _travel_summary(items: list[dict[str, Any]]) -> dict[str, Any]:
    """汇总差旅域槽位级指标；没有这类指标的臂返回空字典."""
    if not any(key in item for item in items for key in TRAVEL_METRICS):
        return {}
    summary: dict[str, Any] = {}
    for key in TRAVEL_METRICS:
        values = [
            float(item[key])
            for item in items
            if isinstance(item.get(key), (int, float)) and not isinstance(item.get(key), bool)
        ]
        summary[key] = round(sum(values) / len(values), 4) if values else None
        summary[f"{key}_tasks"] = len(values)
    summary["travel_forbidden_leak_count"] = sum(
        int(item.get("travel_forbidden_leak_count") or 0) for item in items
    )
    return summary


def summarize(rows: list[dict[str, Any]], arm: str) -> dict[str, Any]:
    """汇总一个子集在单个臂上的指标."""
    raw = [row["arms"][arm] for row in rows if arm in row.get("arms", {})]
    skipped = [item for item in raw if item.get("skipped")]
    items = [item for item in raw if not item.get("skipped")]
    count = len(items)
    if not count:
        return {"task_count": 0, "skipped_count": len(skipped)}
    answered = [item for item in items if not item["abstained"]]
    recall_items = [item for item in items if item["evidence_recall"] is not None]
    summary: dict[str, Any] = {
        "task_count": count,
        "skipped_count": len(skipped),
        "answered_rate": _ratio(len(answered), count),
        "abstain_rate": _ratio(count - len(answered), count),
        "answer_accuracy": _ratio(
            sum(1 for item in answered if item["substring"]), len(answered)
        ),
        "end_to_end_accuracy": _ratio(sum(1 for item in items if item["substring"]), count),
        "mean_f1": round(sum(float(item["f1"]) for item in items) / count, 4),
        "evidence_recall": _ratio(
            sum(1 for item in recall_items if item["evidence_recall"]), len(recall_items)
        ),
        "evidence_recall_tasks": len(recall_items),
        "mean_seconds": round(sum(float(item["seconds"]) for item in items) / count, 2),
        "mean_prompt_tokens": round(
            sum(int(item["prompt_tokens"] or 0) for item in items) / count, 1
        ),
    }
    judged = [item["judge"] for item in items if "judge" in item]
    if judged:
        verdicts = Counter(str(item["verdict"]) for item in judged)
        graded = verdicts.get("CORRECT", 0) + verdicts.get("INCORRECT", 0)
        summary["judge_accuracy_unverified"] = _ratio(verdicts.get("CORRECT", 0), graded)
        summary["judge_graded_tasks"] = graded
        summary["judge_verdicts_unverified"] = dict(verdicts)
    mcq = [item["mcq"] for item in items if "mcq" in item]
    if mcq:
        summary["mcq_accuracy"] = _ratio(sum(1 for item in mcq if item["correct"]), len(mcq))
        summary["mcq_parsed_rate"] = _ratio(
            sum(1 for item in mcq if item["predicted"]), len(mcq)
        )
    summary.update(_travel_summary(items))
    if skipped:
        summary["skipped_reasons"] = sorted(
            {str(item.get("reason", ""))[:200] for item in skipped if item.get("reason")}
        )
    return summary


def aggregate(rows: list[dict[str, Any]], arms: tuple[str, ...]) -> dict[str, Any]:
    """汇总整体与按题型分层的指标."""
    overall = {arm: summarize(rows, arm) for arm in arms}
    by_type: dict[str, Any] = {}
    for question_type in sorted({str(row["question_type"]) for row in rows}):
        subset = [row for row in rows if str(row["question_type"]) == question_type]
        by_type[question_type] = {arm: summarize(subset, arm) for arm in arms}
    return {"overall": overall, "by_question_type": by_type}


def _cell(value: Any) -> str:
    """把指标值渲染成表格单元格；None 显示为 —."""
    if value is None:
        return "—"
    if isinstance(value, float):
        return f"{value:.3f}"
    return str(value)


def markdown(report: dict[str, Any]) -> str:
    """生成简短可审计摘要."""
    meta = report["run_metadata"]
    lines = [
        f"# Vertical memory evaluation — {meta['kind']} end-to-end QA",
        "",
        "> 本地模型 + 本地代理判分，不是任何官方 LLM judge；`official_score` 为 null。",
        "",
        f"Model: `{meta['model']}` · Records: {meta['record_count']} · "
        f"Errors: {meta['error_count']} · Judge: {meta['judge_enabled']} · "
        f"CJK scoring: {meta['cjk_scoring']}",
        f"Dataset: `{meta['dataset']}`",
        "",
        "## Overall",
        "",
        "| Arm | Tasks | answered | answer acc | e2e acc | mean F1 | evidence recall | "
        "judge acc (unverified) | mcq acc | mean s |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for arm, values in report["metrics"]["overall"].items():
        lines.append(
            f"| {arm} | {values['task_count']} | {_cell(values.get('answered_rate'))} | "
            f"{_cell(values.get('answer_accuracy'))} | "
            f"{_cell(values.get('end_to_end_accuracy'))} | {_cell(values.get('mean_f1'))} | "
            f"{_cell(values.get('evidence_recall'))} | "
            f"{_cell(values.get('judge_accuracy_unverified'))} | "
            f"{_cell(values.get('mcq_accuracy'))} | {_cell(values.get('mean_seconds'))} |"
        )
    skipped_arms = [
        (arm, values)
        for arm, values in report["metrics"]["overall"].items()
        if values.get("skipped_count")
    ]
    if skipped_arms:
        lines.extend(["", "## Skipped arms", "", "> 后端不可用，按纪律记 skipped，不写 0。", ""])
        for arm, values in skipped_arms:
            reasons = "；".join(values.get("skipped_reasons") or []) or "未记录原因"
            lines.append(f"- `{arm}`：{values['skipped_count']} 题跳过 —— {reasons}")
    lines.extend(
        [
            "",
            "## By question type",
            "",
            "| Type | Arm | Tasks | answer acc | e2e acc | evidence recall | judge acc | mcq acc |",
            "|---|---|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for question_type, arms in report["metrics"]["by_question_type"].items():
        for arm, values in arms.items():
            lines.append(
                f"| {question_type} | {arm} | {values['task_count']} | "
                f"{_cell(values.get('answer_accuracy'))} | "
                f"{_cell(values.get('end_to_end_accuracy'))} | "
                f"{_cell(values.get('evidence_recall'))} | "
                f"{_cell(values.get('judge_accuracy_unverified'))} | "
                f"{_cell(values.get('mcq_accuracy'))} |"
            )
    travel_arms = [
        (arm, values)
        for arm, values in report["metrics"]["overall"].items()
        if values.get("travel_slot_hit_rate") is not None
    ]
    if travel_arms:
        lines.extend(
            [
                "",
                "## Travel slot metrics",
                "",
                "> 差旅域槽位级指标：判定对象是槽位的**当前有效值**；"
                "`SVR` 是命中里出现应失效值（已被取代/已过期/已删除）的比例；"
                "`PER proxy` 是词面代理口径，不等于已验证的记反率。",
                "",
                "| Arm | slot hit | SVR | delete not applied | adoption | ignored | "
                "PER proxy | exclusion mention | forbidden leaks |",
                "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
            ]
        )
        for arm, values in travel_arms:
            lines.append(
                f"| {arm} | {_cell(values.get('travel_slot_hit_rate'))} | "
                f"{_cell(values.get('travel_svr_rate'))} | "
                f"{_cell(values.get('travel_delete_not_applied_rate'))} | "
                f"{_cell(values.get('travel_adoption_rate'))} | "
                f"{_cell(values.get('travel_ignored_rate'))} | "
                f"{_cell(values.get('travel_per_proxy_rate'))} | "
                f"{_cell(values.get('travel_exclusion_positive_mention_rate'))} | "
                f"{values.get('travel_forbidden_leak_count', 0)} |"
            )
    return "\n".join(lines) + "\n"
