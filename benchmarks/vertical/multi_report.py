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


def summarize(rows: list[dict[str, Any]], arm: str) -> dict[str, Any]:
    """汇总一个子集在单个臂上的指标."""
    items = [row["arms"][arm] for row in rows if arm in row.get("arms", {})]
    count = len(items)
    if not count:
        return {"task_count": 0}
    answered = [item for item in items if not item["abstained"]]
    recall_items = [item for item in items if item["evidence_recall"] is not None]
    summary: dict[str, Any] = {
        "task_count": count,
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
    return "\n".join(lines) + "\n"
