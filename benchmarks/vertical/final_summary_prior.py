"""无证据先验与记忆回答的逐题配对；兼容不同臂名与不同模型."""

from __future__ import annotations

import re
from typing import Any

from benchmarks.vertical.final_summary_metrics import model_entries
from benchmarks.vertical.qa_stats import paired_binary


def _only_arm(row: dict[str, Any]) -> str:
    """取单行唯一的臂名；没有或多臂时返回空字符串."""
    arms = row.get("arms", {})
    return next(iter(arms), "") if len(arms) == 1 else ""


def match_prior_memory_run(
    prior_run: dict[str, Any], memory_runs: list[dict[str, Any]]
) -> dict[str, Any] | None:
    """优先按完整模型名匹配；否则按标签中的 4b/8b/14b 规模匹配.

    找不到唯一候选时返回 None，禁止把 8B prior 与 4B memory 错配成同模型
    对照。不同模型的跨比较只作描述，不进入 paired 检验。
    """
    prior_spec = prior_run.get("spec", {})
    model_name = str(prior_spec.get("model") or "")
    exact = [
        run for run in memory_runs if run.get("spec", {}).get("model") == model_name
    ]
    if len(exact) == 1:
        return exact[0]
    label = str(prior_spec.get("label") or "").lower()
    size = re.search(r"(?<![0-9])(\d+b)(?![0-9])", label)
    if not size:
        return None
    candidates = [
        run
        for run in memory_runs
        if size.group(1)
        in str(run.get("spec", {}).get("model") or run.get("spec", {}).get("label")).lower()
    ]
    return candidates[0] if len(candidates) == 1 else None


def build_prior_evidence(
    reports: list[dict[str, Any]], memory_runs: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """汇总多份 prior 报告，并只对唯一匹配的同模型强制作答 run 做配对."""
    entries: list[dict[str, Any]] = []
    pairs: list[dict[str, Any]] = []
    for report in reports:
        entries.extend(model_entries(report))
        for prior_run in report.get("runs", []):
            memory_run = match_prior_memory_run(prior_run, memory_runs)
            if memory_run is None:
                continue
            pair = prior_vs_memory_paired(memory_run, prior_run)
            pair["label"] = prior_run.get("spec", {}).get("label")
            pair["baseline"] = memory_run.get("spec", {}).get("label")
            pair["evidence_note"] = (
                "prior 臂按设计清空 evidence，不与记忆臂共享证据文本；"
                "这里只对齐题目与判分，不声称同证据 SHA。"
            )
            pairs.append(pair)
    return entries, pairs


def prior_vs_memory_paired(
    memory_run: dict[str, Any], prior_run: dict[str, Any]
) -> dict[str, Any]:
    """按 question_id 对齐默认记忆臂与 prior 臂，输出整体及分题型检验."""
    memory_rows = {
        row["question_id"]: row
        for row in memory_run.get("rows", [])
        if _only_arm(row)
    }
    paired_rows: list[dict[str, Any]] = []
    for row in prior_run.get("rows", []):
        memory_row = memory_rows.get(row["question_id"])
        memory_arm = _only_arm(memory_row or {})
        prior_arm = _only_arm(row)
        if not memory_row or not prior_arm or not memory_arm:
            continue
        paired_rows.append(
            {
                "question_type": row.get("question_type"),
                "arms": {
                    "memory": memory_row["arms"][memory_arm],
                    "prior": row["arms"][prior_arm],
                },
            }
        )
    question_types = sorted(
        {str(row["question_type"]) for row in paired_rows if row.get("question_type")}
    )
    by_type: dict[str, Any] = {}
    for question_type in question_types:
        subset = [row for row in paired_rows if row["question_type"] == question_type]
        by_type[question_type] = paired_binary(subset, "memory", "prior", "substring")
    return {
        "paired_cases": len(paired_rows),
        "overall": paired_binary(paired_rows, "memory", "prior", "substring"),
        "by_question_type": by_type,
        "comparison_note": "仅与匹配规模的强制作答记忆结果配对；缺唯一同模型候选时不比较。",
    }
