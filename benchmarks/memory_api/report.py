"""评测结果落盘: Markdown 报告、CSV 汇总、JSON 原始结果。

报告只描述跑出来的东西: 没跑到的写「未测」, 没接入的写「未接入」, 不做推断。
``official_score`` 恒为 null: 这是本地代理指标, 不是官方 Benchmark 成绩。
段落渲染在 :mod:`benchmarks.memory_api.report_sections`。
"""

from __future__ import annotations

import csv
import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from benchmarks.memory_api.metrics import Metric
from benchmarks.memory_api.report_directions import (
    arm_status_section,
    reproduce_commands,
    write_direction_csv,
)
from benchmarks.memory_api.report_sections import (
    arms_section,
    case_table,
    caveats_section,
    comparison_section,
    diagnostic_section,
    directions_section,
    header,
    metric_table,
    probe_lines,
    repeat_section,
    self_test_section,
)

OFFICIAL_SCORE = None
EVALUATION_TYPE = "local_proxy_not_official"


def _fmt(value: float | None) -> str:
    """指标取值的显示格式。"""
    if value is None:
        return "未测"
    if abs(value - round(value)) < 1e-9 and abs(value) < 1e6:
        return str(round(value))
    return f"{value:.4f}"


def write_records(path: Path, records: list[dict[str, Any]]) -> None:
    """落盘逐条原始记录（JSONL）。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf8", newline="\n") as handle:
        for record in records:
            handle.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")


def write_verdicts(path: Path, verdicts: list[Any]) -> None:
    """落盘逐题判定（JSONL）。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf8", newline="\n") as handle:
        for verdict in verdicts:
            handle.write(json.dumps(verdict.to_dict(), ensure_ascii=False, sort_keys=True) + "\n")


def write_summary_csv(path: Path, metrics: Sequence[Metric | dict[str, Any]]) -> None:
    """落盘指标汇总（CSV, 一行一个指标, 含适用范围与异常处理）。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(
            [
                "metric",
                "label",
                "numerator",
                "denominator",
                "value",
                "unit",
                "status",
                "scope",
                "exceptions",
                "note",
            ]
        )
        for raw in metrics:
            metric = raw if isinstance(raw, Metric) else Metric.from_dict(raw)
            writer.writerow(
                [
                    metric.name,
                    metric.label,
                    metric.numerator,
                    metric.denominator,
                    _fmt(metric.value),
                    metric.unit,
                    metric.status,
                    metric.scope,
                    metric.exceptions,
                    metric.note,
                ]
            )


def write_report(path: Path, payload: dict[str, Any]) -> None:
    """写人类可读的 Markdown 报告。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    metrics = payload.get("metrics", [])
    verdicts = payload.get("cases", [])
    lines = [*header(payload), f"- official_score: `null`（{EVALUATION_TYPE}）", "", "## 指标", ""]
    lines.extend(metric_table(metrics))
    lines.extend(["", "## 逐题结果", ""])
    lines.extend(case_table(verdicts))
    lines.extend(["", "## 未通过检索点明细", ""])
    lines.extend(probe_lines(verdicts))
    lines.extend(reproduce_commands(payload))
    lines.extend(self_test_section(payload))
    lines.extend(directions_section(payload))
    lines.extend(arms_section(payload))
    lines.extend(comparison_section(payload))
    lines.extend(repeat_section(payload))
    lines.extend(diagnostic_section(payload))
    lines.extend(caveats_section(payload))
    lines.extend(arm_status_section(payload))
    lines.extend(
        ["", "## 复现", "", "```powershell", payload.get("reproduce", ""), "```", ""]
    )
    path.write_text("\n".join(lines) + "\n", encoding="utf8")


__all__ = [
    "EVALUATION_TYPE",
    "OFFICIAL_SCORE",
    "write_direction_csv",
    "write_records",
    "write_report",
    "write_summary_csv",
    "write_verdicts",
]
