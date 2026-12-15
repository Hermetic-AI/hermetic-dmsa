"""报告的方向汇总与失败清单辅助。

单独成模块, 让主报告文件保持在体量上限内。
"""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

from benchmarks.memory_api.verdicts import CaseVerdict


def collect_arm_rows(out_dir: Path) -> list[dict[str, Any]]:
    """汇总同一输出目录下的各个实验组结果。

    每个实验组的 ``results.json`` 里已经有与基线的对照, 这里只做一张总表,
    便于一眼看清「哪个开关带来了收益」。
    """
    rows: list[dict[str, Any]] = []
    baseline_path = out_dir / "results.json"
    if baseline_path.exists():
        baseline = json.loads(baseline_path.read_text(encoding="utf8"))
        metrics = {item["name"]: item for item in baseline.get("metrics", [])}
        paired = metrics.get("paired_both_correct_rate", {})
        rows.append(
            {
                "arm": "baseline",
                "label": baseline.get("arm", {}).get("label", "原始系统基线"),
                "features": "",
                "paired": f"{paired.get('numerator')}/{paired.get('denominator')}",
                "fixed": "-",
                "broken": "-",
                "new_defects": "-",
                "changed": "-",
                "conclusion": "对照基准",
            }
        )
    for child in sorted(out_dir.glob("arm-*")):
        path = child / "results.json"
        if not path.exists():
            continue
        payload = json.loads(path.read_text(encoding="utf8"))
        metrics = {item["name"]: item for item in payload.get("metrics", [])}
        paired = metrics.get("paired_both_correct_rate", {})
        comparison = payload.get("comparison") or {}
        change = comparison.get("response_change") or {}
        stats = comparison.get("paired_stats") or {}
        features = payload.get("features_observed") or {}
        active = ",".join(name for name, level in features.items() if level) or "全关"
        rows.append(
            {
                "arm": payload.get("arm", {}).get("name", child.name),
                "label": payload.get("arm", {}).get("label", child.name),
                "features": active,
                "paired": f"{paired.get('numerator')}/{paired.get('denominator')}",
                "fixed": comparison.get("fixed", "-"),
                "broken": comparison.get("broken", "-"),
                "new_defects": comparison.get("new_defect_count", "-"),
                "changed": f"{change.get('changed_probes', '-')}/"
                f"{change.get('compared_probes', '-')}",
                "conclusion": stats.get("conclusion", change.get("conclusion", "-")),
            }
        )
    return rows


def write_arm_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    """落盘实验组总表（CSV）。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(
            ["arm", "label", "features", "paired", "fixed", "broken", "new_defects", "changed"]
        )
        for row in rows:
            writer.writerow(
                [
                    row.get("arm"),
                    row.get("label"),
                    row.get("features"),
                    row.get("paired"),
                    row.get("fixed"),
                    row.get("broken"),
                    row.get("new_defects"),
                    row.get("changed"),
                ]
            )


def arm_status_section(payload: dict[str, Any]) -> list[str]:
    """实验组可用性段落。"""
    arms = payload.get("arm_status") or []
    if not arms:
        return []
    lines = [
        "",
        "## 实验组状态",
        "",
        "| 实验组 | 阶段 | 可用 | 原因 |",
        "| --- | --- | --- | --- |",
    ]
    for item in arms:
        reason = item.get("unavailable_reason") or "—"
        lines.append(
            f"| {item.get('name')} | {item.get('stage')} | "
            f"{'可用' if item.get('available') else '未接入'} | {reason} |"
        )
    return lines

def reproduce_commands(payload: dict[str, Any]) -> list[str]:
    """失败案例的最小复现命令。"""
    arm = payload.get("arm", {})
    failing = _failing_cases(payload.get("cases", []))
    if not failing:
        return []
    lines = ["", "## 失败案例复现命令", ""]
    for case_id in failing:
        lines.append(
            f"- `python -m benchmarks.memory_api.replay --arm {arm.get('name')} "
            f"--out-dir <dir> --case {case_id}`"
        )
    return lines


def write_direction_csv(path: Path, directions: list[dict[str, Any]]) -> None:
    """落盘按方向汇总（CSV）。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["direction", "cases", "probes", "passed", "pass_rate", "defects"])
        for item in directions:
            writer.writerow(
                [
                    item.get("direction"),
                    item.get("cases"),
                    item.get("probes"),
                    item.get("passed"),
                    item.get("pass_rate"),
                    "; ".join(
                        f"{key}x{value}" for key, value in sorted(item.get("defects", {}).items())
                    ),
                ]
            )

def _failing_cases(verdicts: list[CaseVerdict | dict[str, Any]]) -> list[str]:
    """出现过未通过检索点的题号。"""
    failed: list[str] = []
    for raw in verdicts:
        verdict = raw if isinstance(raw, CaseVerdict) else CaseVerdict.from_dict(raw)
        if any(not probe.passed for probe in verdict.probes) and verdict.case_id not in failed:
            failed.append(verdict.case_id)
    return failed
