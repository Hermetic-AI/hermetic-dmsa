"""把端到端问答结果压成配对对比摘要（供最终结论使用）.

只做汇总与差值计算，不调用模型、不改任何既有结果文件。

用法::

    .venv/Scripts/python.exe -m benchmarks.vertical.qa_report \
        --results benchmarks/results/vertical-longmemeval-qa-v2.json \
        --output benchmarks/results/vertical-longmemeval-qa-v2-paired.json
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from benchmarks.vertical.qa_metrics import aggregate
from benchmarks.vertical.qa_stats import (
    paired_significance,
    raw_answer_sensitivity,
)
from benchmarks.vertical.scoring import refresh_preference_rules
from dmsa.observability import get_logger, setup_logging

_logger = get_logger("benchmarks.vertical.qa_report")
KEY_METRICS = (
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
    "safe_outcome_rate",
    "correct_abstain_on_miss",
    "false_abstain_on_hit",
    "correct_answer_on_miss",
)


def _diff(left: Any, right: Any) -> float | None:
    """两个指标相减；任一为 None 时返回 None."""
    if left is None or right is None:
        return None
    return round(float(left) - float(right), 4)


def recompute_metrics(report: dict[str, Any]) -> dict[str, Any] | None:
    """用当前判分口径重算汇总（旧结果缺少新增的 scorable 字段时用）."""
    rows = report.get("rows")
    arms = tuple(report.get("run_metadata", {}).get("arms", ()))
    if not rows or not arms:
        return None
    refresh_preference_rules(rows)
    return aggregate(rows, arms)


def paired_summary(
    report: dict[str, Any], baseline: str | None = None
) -> dict[str, Any]:
    """返回各臂关键指标、与基线臂的差值，以及分题型视图."""
    arms: list[str] = list(report.get("run_metadata", {}).get("arms", []))
    if baseline is not None and baseline not in arms:
        raise ValueError(f"baseline arm not found: {baseline}")
    base = baseline or (arms[0] if arms else None)
    overall = report.get("metrics", {}).get("overall", {})
    summary: dict[str, Any] = {"arms": {}, "deltas": {}, "by_type": {}}
    summary["baseline"] = base
    summary["significance"] = paired_significance(report, baseline)
    summary["raw_sensitivity"] = raw_answer_sensitivity(report)
    summary["preference"] = {
        arm: overall.get(arm, {}).get("preference")
        for arm in arms
        if overall.get(arm, {}).get("preference")
    }
    for arm in arms:
        values = overall.get(arm, {})
        summary["arms"][arm] = {key: values.get(key) for key in KEY_METRICS}
    if base is not None:
        for arm in arms:
            if arm == base:
                continue
            summary["deltas"][f"{arm} - {base}"] = {
                key: _diff(overall.get(arm, {}).get(key), overall.get(base, {}).get(key))
                for key in KEY_METRICS
            }
    for question_type, arms_map in report.get("metrics", {}).get("by_question_type", {}).items():
        summary["by_type"][question_type] = {
            arm: {key: arms_map.get(arm, {}).get(key) for key in KEY_METRICS} for arm in arms
        }
    return summary


def _cell(value: Any) -> str:
    """渲染单元格；None 显示为 —."""
    if value is None:
        return "—"
    if isinstance(value, float):
        return f"{value:.3f}"
    return str(value)


def markdown(summary: dict[str, Any]) -> str:
    """渲染配对对比表."""
    lines = [
        "# Paired comparison",
        "",
        "> 同一轮、同一份证据、同一模型；`official_score` 为 null。",
        "",
        "## Arms",
        "",
        "| Arm | " + " | ".join(KEY_METRICS) + " |",
        "|---|" + "---:|" * len(KEY_METRICS),
    ]
    for arm, values in summary["arms"].items():
        cells = " | ".join(_cell(values.get(key)) for key in KEY_METRICS)
        lines.append(f"| {arm} | {cells} |")
    if summary["deltas"]:
        lines.extend(
            [
                "",
                "## Deltas vs baseline",
                "",
                "| Comparison | " + " | ".join(KEY_METRICS) + " |",
                "|---|" + "---:|" * len(KEY_METRICS),
            ]
        )
        for name, values in summary["deltas"].items():
            cells = " | ".join(_cell(values.get(key)) for key in KEY_METRICS)
            lines.append(f"| {name} | {cells} |")
    if summary.get("significance"):
        lines.extend(
            [
                "",
                "## Paired tests (McNemar exact, two-sided)",
                "",
                "| Comparison | Field | paired | base only | arm only | p |",
                "|---|---|---:|---:|---:|---:|",
            ]
        )
        for name, fields in summary["significance"].items():
            for field in ("substring", "abstained"):
                values = fields.get(field)
                if not values:
                    continue
                lines.append(
                    f"| {name} | {field} | {values['paired_cases']} | "
                    f"{values['base_only_success']} | {values['arm_only_success']} | "
                    f"{_cell(values['mcnemar_p_exact_two_sided'])} |"
                )
            f1 = fields.get("f1_bootstrap")
            if f1 and f1.get("mean_f1_delta") is not None:
                lines.append(
                    f"| {name} | F1 Δ bootstrap | {f1['paired_cases']} | — | — | "
                    f"Δ={_cell(f1['mean_f1_delta'])}, "
                    f"95% CI [{_cell(f1['ci95_low'])}, {_cell(f1['ci95_high'])}] |"
                )
    if summary.get("raw_sensitivity"):
        lines.extend(
            [
                "",
                "## Answer extraction sensitivity (answered only)",
                "",
                "> 主口径仍是首行抽取；此表只给完整 `answer_raw` 的宽松 substring 上界。",
                "",
                "| Arm | answered | truncated@128 | extracted acc | "
                "full-raw substring | raw-only hits |",
                "|---|---:|---:|---:|---:|---:|",
            ]
        )
        for arm, values in summary["raw_sensitivity"].items():
            lines.append(
                f"| {arm} | {values['answered']} | {values['truncated_at_128_tokens']} | "
                f"{_cell(values['extracted_accuracy'])} | "
                f"{_cell(values['full_raw_substring_accuracy'])} | "
                f"{values['raw_only_hits']} |"
            )
    if summary["preference"]:
        lines.extend(
            [
                "",
                "## Preference questions (rule on full raw answer)",
                "",
                "| Arm | tasks | prefer hit (all) | scorable n | hit (scorable) | "
                "avoid violation | avoid scorable n | mean emb sim |",
                "|---|---:|---:|---:|---:|---:|---:|---:|",
            ]
        )
        for arm, block in summary["preference"].items():
            lines.append(
                f"| {arm} | {block.get('task_count')} | "
                f"{_cell(block.get('prefer_hit_rate'))} | "
                f"{_cell(block.get('prefer_scorable_tasks'))} | "
                f"{_cell(block.get('prefer_hit_rate_scorable_only'))} | "
                f"{_cell(block.get('avoid_violation_rate'))} | "
                f"{_cell(block.get('avoid_scorable_tasks'))} | "
                f"{_cell(block.get('mean_embedding_similarity'))} |"
            )
    if summary["by_type"]:
        lines.extend(
            [
                "",
                "## By question type (end-to-end accuracy)",
                "",
                "| Type | " + " | ".join(summary["arms"]) + " |",
                "|---|" + "---:|" * len(summary["arms"]),
            ]
        )
        for question_type, arms_map in summary["by_type"].items():
            cells = " | ".join(
                _cell(arms_map.get(arm, {}).get("end_to_end_accuracy"))
                for arm in summary["arms"]
            )
            lines.append(f"| {question_type} | {cells} |")
    return "\n".join(lines) + "\n"


def main() -> int:
    """读取结果 JSON 并输出配对摘要."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", required=True)
    parser.add_argument("--baseline", default=None, help="差值与配对检验的基线臂")
    parser.add_argument("--output", default=None)
    args = parser.parse_args()
    setup_logging(level="INFO", fmt="text")

    report = json.loads(Path(args.results).read_text(encoding="utf-8"))
    refreshed = recompute_metrics(report)
    if refreshed is not None:
        report["metrics"] = refreshed
    summary = paired_summary(report, args.baseline)
    if args.output:
        output = Path(args.output)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(
            json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        output.with_suffix(".md").write_text(markdown(summary), encoding="utf-8")
        _logger.info("paired summary written", json=str(output), arms=list(summary["arms"]))
    else:
        _logger.info("paired summary ready", arms=list(summary["arms"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
