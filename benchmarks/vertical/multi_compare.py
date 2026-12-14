"""跨数据集 smoke/100 题结果对比.

读取多个 ``multi_cli`` 结果 JSON，输出统一口径的 Markdown 表与结构化 JSON。
只比较**相同 arm** 的本地代理指标；不把不同抽样、不同题型构成的数字
解释为数据集之间的优劣。
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from dmsa.observability import get_logger, setup_logging

_logger = get_logger("benchmarks.vertical.multi_compare")


def load_report(path: str | Path) -> dict[str, Any]:
    """读取单个结果 JSON；结构不符时抛 ValueError（CLI 输入错误）."""
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or "metrics" not in payload:
        raise ValueError(f"not a multi_cli report: {path}")
    return payload


def _dataset_label(path: Path, report: dict[str, Any]) -> str:
    """优先用输出文件名中的可读标签，其次用 kind."""
    stem = path.stem
    for prefix in ("vertical-",):
        if stem.startswith(prefix):
            stem = stem[len(prefix) :]
    for suffix in ("-qa-100-1207", "-qa-smoke-1206-reparsed", "-qa-smoke-1206"):
        if stem.endswith(suffix):
            return stem[: -len(suffix)]
    return stem


def compare(reports: list[tuple[Path, dict[str, Any]]]) -> dict[str, Any]:
    """汇总为 ``{datasets, arms, rows}``，保留抽样元数据与错误数."""
    rows: list[dict[str, Any]] = []
    for path, report in reports:
        meta = report.get("run_metadata", {})
        for arm, values in report.get("metrics", {}).get("overall", {}).items():
            rows.append(
                {
                    "dataset": _dataset_label(path, report),
                    "kind": meta.get("kind"),
                    "arm": arm,
                    "n": values.get("task_count"),
                    "answer_acc": values.get("answer_accuracy"),
                    "e2e_acc": values.get("end_to_end_accuracy"),
                    "mean_f1": values.get("mean_f1"),
                    "evidence_recall": values.get("evidence_recall"),
                    "recall_n": values.get("evidence_recall_tasks"),
                    "judge_acc": values.get("judge_accuracy_unverified"),
                    "judge_n": values.get("judge_graded_tasks"),
                    "mcq_acc": values.get("mcq_accuracy"),
                    "mcq_parsed": values.get("mcq_parsed_rate"),
                    "errors": meta.get("error_count"),
                    "sampling": meta.get("sampling", {}).get("mode"),
                    "strata_selected": meta.get("sampling", {}).get("strata_selected"),
                    "source": str(path),
                }
            )
    return {"official_score": None, "rows": rows}


def _fmt(value: Any) -> str:
    """None 显示为 —，浮点保留三位."""
    if value is None:
        return "—"
    if isinstance(value, float):
        return f"{value:.3f}"
    return str(value)


def to_markdown(summary: dict[str, Any]) -> str:
    """渲染对比表，并明确 judge 未标定与抽样差异."""
    lines = [
        "# 跨数据集本地评测对比",
        "",
        "> 本地模型与代理判分；`official_score: null`。",
        "> 不同数据集的题型构成、抽样方式和 gold 形态不同，",
        "> **不能**把此表解释为数据集难度或方法优劣排名。",
        "",
        "| Dataset | Arm | n | ans acc | e2e | F1 | R@5 (n) | judge (n) | MCQ | errors |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for row in summary["rows"]:
        lines.append(
            f"| {row['dataset']} | {row['arm']} | {_fmt(row['n'])} | "
            f"{_fmt(row['answer_acc'])} | {_fmt(row['e2e_acc'])} | "
            f"{_fmt(row['mean_f1'])} | {_fmt(row['evidence_recall'])}"
            f" ({_fmt(row['recall_n'])}) | {_fmt(row['judge_acc'])}"
            f" ({_fmt(row['judge_n'])}) | {_fmt(row['mcq_acc'])} | "
            f"{_fmt(row['errors'])} |"
        )
    return "\n".join(lines) + "\n"


def main() -> int:
    """读取多个结果并写 ``-compare.json`` / ``-compare.md``."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inputs", nargs="+")
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    setup_logging(level="INFO", fmt="text")
    reports = [(Path(name), load_report(name)) for name in args.inputs]
    summary = compare(reports)
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    output.with_suffix(".md").write_text(to_markdown(summary), encoding="utf-8")
    _logger.info("wrote comparison", output=str(output), rows=len(summary["rows"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
