"""检索规则门与模型首行 UNKNOWN 的组合反事实评估.

不重新调用模型：同一题的已保存回答在不同布尔门决策下复用或替换为 UNKNOWN。
覆盖度门使用实际冻结证据，top-1 分数门使用同 arm 的 hits dump；阈值来自
先验默认值或无标签中位数，不在公开答案上选择。召回标签只是 gold-session
代理；空回答、UNKNOWN 与实质作答分开计数。
"""

from __future__ import annotations

import math
from typing import Any

from benchmarks.vertical.errors import VerticalEvalError
from benchmarks.vertical.gate import evidence_coverage
from benchmarks.vertical.gate_combination_metrics import (
    GATE_NAMES,
    gate_decisions,
    gold_text,
    is_unknown,
    point_metrics,
    signal_overlap,
)
from benchmarks.vertical.gate_eval import evidence_recall, median_top1
from benchmarks.vertical.gate_score_sweep import qa_rows_for_source
from benchmarks.vertical.gate_sweep import apply_decision
from benchmarks.vertical.hits_evidence import evidence_text


def _index_dump(rows: list[dict[str, Any]], arm: str) -> dict[str, dict[str, Any]]:
    """按题索引指定检索 arm，重复 ID 视为输入损坏."""
    result: dict[str, dict[str, Any]] = {}
    for row in rows:
        if row.get("arm") != arm:
            continue
        question_id = str(row.get("question_id"))
        if question_id in result:
            raise VerticalEvalError(f"duplicate dump row for {question_id} arm={arm}")
        result[question_id] = row
    return result


def _index_evidence(rows: list[dict[str, Any]], arm: str) -> dict[str, dict[str, Any]]:
    """索引冻结证据；有 arm 字段时只接受与答案相同的 arm."""
    has_arm = any("arm" in row for row in rows)
    result: dict[str, dict[str, Any]] = {}
    for row in rows:
        if has_arm and row.get("arm") != arm:
            continue
        question_id = str(row.get("question_id"))
        if question_id in result:
            raise VerticalEvalError(f"duplicate evidence row for {question_id}")
        result[question_id] = row
    if not result:
        raise VerticalEvalError(f"evidence contains no rows for arm={arm}")
    return result


def _connect_rows(
    rows: list[dict[str, Any]],
    dump: dict[str, dict[str, Any]],
    evidence: dict[str, dict[str, Any]],
    *,
    source_arm: str,
    coverage_threshold: float,
    score_threshold: float,
    max_chars: int,
) -> tuple[
    list[dict[str, Any]], dict[str, dict[str, bool]], dict[str, dict[str, Any]]
]:
    """校验逐题连接，并计算 recall/coverage/score/unknown 四类布尔信号."""
    signals: dict[str, dict[str, bool]] = {}
    originals: dict[str, dict[str, Any]] = {}
    converted: list[dict[str, Any]] = []
    for row in rows:
        question_id = str(row.get("question_id"))
        if question_id in originals:
            raise VerticalEvalError(f"duplicate QA row for {question_id}")
        source = row.get("arms", {}).get(source_arm)
        dumped = dump.get(question_id)
        if not isinstance(source, dict) or dumped is None:
            raise VerticalEvalError(f"row {question_id} missing answer or retrieval dump")
        recalled = evidence_recall(
            dumped.get("ranked") or [], dumped.get("gold_session_ids") or []
        )
        if (
            source.get("evidence_recall") is not None
            and bool(source["evidence_recall"]) != recalled
        ):
            raise VerticalEvalError(f"row {question_id} QA/dump recall mismatch")
        hits = dumped.get("hits") or []
        text = evidence_text(hits, max_chars)
        if evidence:
            frozen = evidence.get(question_id)
            if frozen is None:
                raise VerticalEvalError(f"row {question_id} missing frozen evidence")
            if str(frozen.get("question", "")) != str(row.get("question", "")):
                raise VerticalEvalError(f"row {question_id} question/evidence mismatch")
            text = str(frozen.get("evidence") or "")
        if (
            source.get("evidence_chars") is not None
            and int(source["evidence_chars"]) != len(text)
        ):
            raise VerticalEvalError(f"row {question_id} evidence length mismatch")
        if str(dumped.get("question", "")) != str(row.get("question", "")):
            raise VerticalEvalError(f"row {question_id} dump/question mismatch")
        if dumped.get("question_type") != row.get("question_type"):
            raise VerticalEvalError(f"row {question_id} question_type mismatch")
        if "gold_answer" in dumped and dumped.get("gold_answer") != row.get("gold_answer"):
            raise VerticalEvalError(f"row {question_id} gold_answer mismatch")
        score = float(hits[0].get("score", 0.0)) if hits else 0.0
        signals[question_id] = {
            "recall": recalled,
            "coverage": not hits or evidence_coverage(
                str(row.get("question", "")), text
            ) < coverage_threshold,
            "score": not hits or score < score_threshold,
            "unknown": is_unknown(source),
        }
        originals[question_id] = source
        prepared = dict(source, evidence_recall=recalled)
        new_row = {key: value for key, value in row.items() if key != "arms"}
        new_row["arms"] = {source_arm: prepared}
        converted.append(new_row)
    return converted, signals, originals


def evaluate_run(
    report: dict[str, Any],
    dump_rows: list[dict[str, Any]],
    *,
    source_arm: str,
    dump_arm: str,
    evidence_rows: list[dict[str, Any]] | None,
    coverage_threshold: float,
    score_threshold: float,
    max_chars: int,
) -> dict[str, Any]:
    """评估报告中的唯一目标 run；缺连接或召回冲突时硬失败."""
    matching = [
        run for run in report.get("runs", [])
        if source_arm in run.get("metrics", {}).get("overall", {})
    ]
    if len(matching) != 1:
        raise VerticalEvalError(f"expected exactly one run containing {source_arm}")
    run = matching[0]
    rows = qa_rows_for_source(report, source_arm)
    if run.get("record_count") is not None and int(run["record_count"]) != len(rows):
        raise VerticalEvalError(
            f"record_count {run['record_count']} != selected rows {len(rows)}"
        )
    dump = _index_dump(dump_rows, dump_arm)
    evidence = _index_evidence(evidence_rows, source_arm) if evidence_rows else {}
    converted, signals, originals = _connect_rows(
        rows, dump, evidence,
        source_arm=source_arm, coverage_threshold=coverage_threshold,
        score_threshold=score_threshold, max_chars=max_chars,
    )
    decisions = {
        question_id: gate_decisions(
            base=bool(original.get("abstained")),
            coverage=signals[question_id]["coverage"],
            score=signals[question_id]["score"],
            unknown=signals[question_id]["unknown"],
        )
        for question_id, original in originals.items()
    }
    for row in converted:
        question_id = str(row["question_id"])
        source = row["arms"][source_arm]
        gold = gold_text(row)
        row["arms"] = {
            name: (
                dict(source) if name == "saved_answers"
                else apply_decision(
                    source, abstain=decisions[question_id][name], gold=gold
                )
            )
            for name in GATE_NAMES
        }
    recalls = {qid: item["recall"] for qid, item in signals.items()}
    metrics = {
        name: point_metrics(
            converted, name,
            {qid: values[name] for qid, values in decisions.items()},
            recalls, originals,
        )
        for name in GATE_NAMES
    }
    spec = run.get("spec", {})
    return {
        "label": spec.get("label"),
        "model": spec.get("model"),
        "prompt_mode": run.get("prompt_mode"),
        "force_answer": run.get("force_answer"),
        "system_delivery": run.get("system_delivery"),
        "system_prompt_sha256": run.get("system_prompt_sha256"),
        "stop_at_newline": run.get("stop_at_newline"),
        "max_tokens": run.get("max_tokens"),
        "num_ctx": run.get("num_ctx"),
        "record_count": run.get("record_count"),
        "error_count": run.get("error_count"),
        "question_ids": sorted(originals),
        "signal_overlap": signal_overlap(signals),
        "gates": metrics,
    }


def build_report(
    reports: list[dict[str, Any]], dump_rows: list[dict[str, Any]], *,
    source_arm: str, dump_arm: str, evidence_rows: list[dict[str, Any]] | None,
    evidence_sha256: str | None, coverage_threshold: float,
    score_threshold: float, max_chars: int,
    score_threshold_source: str | None = None,
) -> dict[str, Any]:
    """评估多个模型并记录跨 run 证据、题目与解码一致性."""
    if not math.isfinite(coverage_threshold) or not 0.0 <= coverage_threshold <= 1.0:
        raise VerticalEvalError("coverage_threshold must be finite and in [0, 1]")
    if not math.isfinite(score_threshold):
        raise VerticalEvalError("score_threshold must be finite")
    if max_chars <= 0:
        raise VerticalEvalError("max_chars must be positive")
    if not reports:
        raise VerticalEvalError("at least one QA report is required")
    if evidence_rows is not None and not evidence_rows:
        raise VerticalEvalError("frozen evidence is empty")
    selected_dump = [row for row in dump_rows if row.get("arm") == dump_arm]
    median_value = median_top1(selected_dump)
    models = [
        evaluate_run(
            report, dump_rows, source_arm=source_arm, dump_arm=dump_arm,
            evidence_rows=evidence_rows, coverage_threshold=coverage_threshold,
            score_threshold=score_threshold, max_chars=max_chars,
        )
        for report in reports
    ]
    question_sets = [set(model.pop("question_ids")) for model in models]
    shas = [report.get("run_metadata", {}).get("evidence_sha256") for report in reports]
    if evidence_sha256 and any(sha != evidence_sha256 for sha in shas):
        raise VerticalEvalError("QA report evidence SHA does not match frozen evidence")
    return {
        "schema_version": "gate-combination-v1",
        "official_score": None,
        "source_arm": source_arm,
        "dump_arm": dump_arm,
        "coverage_threshold": coverage_threshold,
        "score_threshold": score_threshold,
        "score_threshold_source": score_threshold_source or (
            "unlabeled_median_top1" if score_threshold == round(median_value, 6) else "cli"
        ),
        "max_chars": max_chars,
        "coverage_source": "frozen_evidence" if evidence_rows else "hits_reconstructed",
        "evidence_sha256": evidence_sha256,
        "same_evidence_sha256": bool(shas)
        and all(isinstance(sha, str) and sha and sha == shas[0] for sha in shas),
        "same_question_ids": bool(question_sets) and all(
            ids == question_sets[0] for ids in question_sets[1:]
        ),
        "same_system_prompt_sha256": len(
            {model["system_prompt_sha256"] for model in models}
        ) == 1,
        "same_stop_at_newline": len({model["stop_at_newline"] for model in models}) == 1
        and all(isinstance(model["stop_at_newline"], bool) for model in models),
        "selection_warning": (
            "阈值不使用公开答案选择；所有门均为已保存回答的反事实重放。"
            "gold-session 未命中只是代理标签，实质作答/空回答/UNKNOWN 分开统计。"
        ),
        "models": models,
    }

