"""gold-session oracle 回答上限的汇总与配对；严禁当成可部署检索臂."""

from __future__ import annotations

from typing import Any

from benchmarks.vertical.answer_sensitivity import extraction_sensitivity
from benchmarks.vertical.final_summary_metrics import model_entries
from benchmarks.vertical.qa_stats import paired_binary, paired_f1_bootstrap


def _one_arm(row: dict[str, Any]) -> str:
    """取 row 唯一臂名，多臂/空行返回空字符串."""
    arms = row.get("arms", {})
    return next(iter(arms), "") if len(arms) == 1 else ""


def _select_baseline(
    sparse_forced: dict[str, Any], oracle_run: dict[str, Any]
) -> dict[str, Any] | None:
    """只选择与 oracle 相同模型的 baseline；同模型多 run 时不猜测."""
    runs = [run for run in sparse_forced.get("runs", []) if isinstance(run, dict)]
    model = oracle_run.get("spec", {}).get("model")
    if model:
        matches = [run for run in runs if run.get("spec", {}).get("model") == model]
        return matches[0] if len(matches) == 1 else None
    return runs[0] if len(runs) == 1 else None


def _pair(base_run: dict[str, Any], oracle_run: dict[str, Any]) -> dict[str, Any]:
    """按题对齐同模型 sparse 与 oracle；证据不同，不是同证据对照."""
    base_rows = {row["question_id"]: row for row in base_run.get("rows", [])}
    paired: list[dict[str, Any]] = []
    for row in oracle_run.get("rows", []):
        base = base_rows.get(row["question_id"])
        base_arm = _one_arm(base or {})
        oracle_arm = _one_arm(row)
        if not base or not base_arm or not oracle_arm:
            continue
        paired.append(
            {
                "arms": {
                    "baseline": base["arms"][base_arm],
                    "oracle": row["arms"][oracle_arm],
                }
            }
        )
    return {
        "paired_cases": len(paired),
        "substring": paired_binary(paired, "baseline", "oracle", "substring"),
        "f1_bootstrap": paired_f1_bootstrap(paired, "baseline", "oracle"),
        "note": "same questions/model, different evidence; oracle uses gold session IDs",
    }


def oracle_summary(
    report: dict[str, Any] | None,
    sparse_forced: dict[str, Any],
    *,
    kind: str = "session",
    evidence_rows: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """提取 session/chunk oracle 指标；baseline 必须同模型，否则不配对."""
    if not report or not report.get("runs"):
        return {}
    run = report["runs"][0]
    entries = model_entries(report)
    baseline_run = _select_baseline(sparse_forced, run)
    limitations = [
        "使用 answer_session_ids，生产检索不可获得",
        "与 sparse top-5 chunk 的证据形态不同，差值不能全部归因于会话召回",
    ]
    if kind == "chunk":
        limitations = [
            "先取 top-50 sparse 候选再按 answer_session_ids 过滤；候选池外的 gold chunk 无法恢复",
            "最多保留 5 个 gold chunk，仍受每块 1200 字符与既有 packing 影响",
            "不是完美片段级 oracle，也不是生产可部署检索臂",
        ]
    else:
        limitations.insert(1, "不是片段级完美证据；会话全文受单会话/总字符预算截断")
    block = {
        "kind": kind,
        "deployable": False,
        "oracle": True,
        "label": run.get("spec", {}).get("label"),
        "evidence_sha256": report.get("run_metadata", {}).get("evidence_sha256"),
        "record_count": run.get("record_count"),
        "error_count": run.get("error_count"),
        "models": entries,
        "answer_extraction_sensitivity": extraction_sensitivity(run),
        "baseline_model": run.get("spec", {}).get("model"),
        "vs_sparse_same_model": _pair(baseline_run, run) if baseline_run else {},
        "limitations": limitations,
    }
    if kind == "chunk":
        rows = evidence_rows or []
        counts = [int(row.get("gold_chits") or 0) for row in rows]
        block["evidence_coverage"] = {
            "evidence_rows": len(rows),
            "rows_without_gold_chunk": sum(count == 0 for count in counts),
            "gold_chit_total": sum(counts),
            "gold_chit_distribution": {
                str(value): counts.count(value) for value in sorted(set(counts))
            },
            "candidate_k": next((row.get("candidate_k") for row in rows), None),
        }
    return block


def oracle_blocks(
    session_report: dict[str, Any] | None,
    chunk_report: dict[str, Any] | None,
    sparse_forced: dict[str, Any],
    chunk_evidence_rows: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """构造最终汇总中的两个独立 oracle 块，避免混淆证据形态."""
    return {
        "oracle_gold_session_120": oracle_summary(session_report, sparse_forced),
        "oracle_gold_chunk_120": oracle_summary(
            chunk_report,
            sparse_forced,
            kind="chunk",
            evidence_rows=chunk_evidence_rows,
        ),
    }


def oracle_markdown(block: dict[str, Any]) -> list[str]:
    """渲染不可部署 oracle 上限及 sparse 配对."""
    if not block:
        return []
    is_chunk = block.get("kind") == "chunk"
    title = (
        "Gold-filtered chunk oracle — NOT DEPLOYABLE"
        if is_chunk
        else "Gold-session oracle context — NOT DEPLOYABLE"
    )
    lines = [
        "",
        f"## {title}",
        "",
        "> 使用 answer_session_ids；不是完美片段级 oracle，也不是生产可部署臂。",
        "",
        "| Label | n | errors | e2e acc | mean F1 |",
        "|---|---:|---:|---:|---:|",
    ]
    for model in block.get("models", []):
        lines.append(
            f"| {model.get('label')} | {model.get('task_count')} | "
            f"{block.get('error_count')} | {model.get('end_to_end_accuracy')} | "
            f"{model.get('mean_f1')} |"
        )
    sensitivity = block.get("answer_extraction_sensitivity") or {}
    if sensitivity:
        lines.append(
            f"\nanswer extraction: first-line={sensitivity.get('extracted_accuracy')}, "
            f"tail={sensitivity.get('tail_accuracy')}, full-raw upper bound="
            f"{sensitivity.get('full_raw_substring_upper_bound')}, "
            f"truncated@128={sensitivity.get('truncated_at_128_tokens')}/"
            f"{sensitivity.get('compared_answered_with_raw')}."
        )
    coverage = block.get("evidence_coverage") or {}
    if coverage:
        lines.append(
            f"\ncandidate_k={coverage.get('candidate_k')}, "
            f"rows without gold chunk={coverage.get('rows_without_gold_chunk')}/"
            f"{coverage.get('evidence_rows')}, "
            f"retained gold chunks={coverage.get('gold_chit_total')}."
        )
    pair = block.get("vs_sparse_same_model", {})
    test = pair.get("substring", {})
    if test:
        f1 = pair.get("f1_bootstrap", {})
        lines.append(
            f"\nvs sparse ({block.get('baseline_model')}) on "
            f"{pair.get('paired_cases')} tasks: "
            f"sparse-only={test.get('base_only_success')}, "
            f"oracle-only={test.get('arm_only_success')}, "
            f"p={test.get('mcnemar_p_exact_two_sided')}; "
            f"F1 Δ={f1.get('mean_f1_delta')} "
            f"95% CI [{f1.get('ci95_low')}, {f1.get('ci95_high')}]."
        )
    return lines
