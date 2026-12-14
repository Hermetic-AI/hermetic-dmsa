"""离线答案抽取敏感性：只重判已保存的 answer_raw，不重新调用模型."""

from __future__ import annotations

from typing import Any

from benchmarks.vertical.answer_replay import extract_answer_tail
from benchmarks.vertical.qa_text import score_answer


def _golds(row: dict[str, Any]) -> list[str]:
    """把单题 gold answer 统一成字符串列表."""
    raw = row.get("gold_answer") or []
    return [str(item) for item in (raw if isinstance(raw, list) else [raw])]


def unknown_answer_count(run: dict[str, Any]) -> int:
    """统计首行答案以 UNKNOWN 开头的条数；force_answer 不会阻止模型这样输出."""
    overall = run.get("metrics", {}).get("overall", {})
    arm = next(iter(overall), "")
    return sum(
        1
        for row in run.get("rows", [])
        for values in [row.get("arms", {}).get(arm)]
        if isinstance(values, dict)
        and str(values.get("answer") or "").strip().upper().startswith("UNKNOWN")
    )


def empty_raw_count(run: dict[str, Any]) -> int:
    """统计非弃答但 answer_raw 为空白的回答数（如首行停止过早）."""
    overall = run.get("metrics", {}).get("overall", {})
    arm = next(iter(overall), "")
    return sum(
        1
        for row in run.get("rows", [])
        for values in [row.get("arms", {}).get(arm)]
        if isinstance(values, dict)
        and not values.get("abstained")
        and values.get("answer_raw") is not None
        and not str(values.get("answer_raw")).strip()
    )


def truncation_count(run: dict[str, Any]) -> tuple[int, int]:
    """按 run 的实际 token 上限统计 (生成达到上限数, 有 raw 的作答数)."""
    overall = run.get("metrics", {}).get("overall", {})
    arm = next(iter(overall), "")
    limit = int(run.get("max_tokens") or 128)
    compared = truncated = 0
    for row in run.get("rows", []):
        values = row.get("arms", {}).get(arm)
        if not isinstance(values, dict) or values.get("abstained"):
            continue
        if values.get("answer_raw") is None:
            continue
        compared += 1
        truncated += int(values.get("eval_tokens") == limit)
    return truncated, compared


def extraction_sensitivity(run: dict[str, Any]) -> dict[str, Any]:
    """统计一个模型 run 的首行/tail/全文 substring 命中差异.

    只比较非弃答且有 ``answer_raw`` 的行；样本数与 128-token 截断数显式保留。
    全文 substring 是宽松上界，不替代主口径，也不代表答案语义正确。
    """
    overall = run.get("metrics", {}).get("overall", {})
    arm = next(iter(overall), "")
    compared = truncated = 0
    limit = int(run.get("max_tokens") or 128)
    extracted_hits = tail_hits = raw_hits = 0
    tail_only = extracted_only = 0
    for row in run.get("rows", []):
        values = row.get("arms", {}).get(arm)
        if not isinstance(values, dict) or values.get("abstained"):
            continue
        raw = values.get("answer_raw")
        if raw is None:
            continue
        compared += 1
        truncated += int(values.get("eval_tokens") == limit)
        golds = _golds(row)
        extracted = bool(values.get("substring"))
        tail = bool(score_answer(extract_answer_tail(str(raw)), golds)["substring"])
        full = bool(score_answer(str(raw), golds)["substring"])
        extracted_hits += int(extracted)
        tail_hits += int(tail)
        raw_hits += int(full)
        tail_only += int(tail and not extracted)
        extracted_only += int(extracted and not tail)

    def ratio(hits: int) -> float | None:
        """安全比例；无比较样本时为 None."""
        return round(hits / compared, 4) if compared else None

    return {
        "label": run.get("spec", {}).get("label"),
        "arm": arm or None,
        "compared_answered_with_raw": compared,
        "truncated_at_128_tokens": truncated,
        "token_limit": limit,
        "extracted_accuracy": ratio(extracted_hits),
        "tail_accuracy": ratio(tail_hits),
        "full_raw_substring_upper_bound": ratio(raw_hits),
        "tail_only_hits_vs_extracted": tail_only,
        "extracted_only_hits_vs_tail": extracted_only,
        "note": "离线重判，不重新生成；全文匹配是宽松上界，不是官方或语义判分。",
    }


def sensitivity_markdown(entries: list[dict[str, Any]]) -> list[str]:
    """渲染模型回答预算与抽取口径敏感性表."""
    if not entries:
        return []
    lines = [
        "",
        "### Answer extraction / 128-token truncation sensitivity",
        "",
        "| Label | n | truncated | first-line acc | tail acc | full-raw upper bound |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for item in entries:
        lines.append(
            f"| {item.get('label')} | {item.get('compared_answered_with_raw')} | "
            f"{item.get('truncated_at_128_tokens')} | "
            f"{item.get('extracted_accuracy')} | {item.get('tail_accuracy')} | "
            f"{item.get('full_raw_substring_upper_bound')} |"
        )
    return lines


def reports_extraction_sensitivity(
    reports: list[dict[str, Any] | None],
) -> list[dict[str, Any]]:
    """汇总多个模型报告；None 与空 run 不产生条目."""
    return [
        extraction_sensitivity(run)
        for report in reports
        if report
        for run in report.get("runs", [])
    ]
