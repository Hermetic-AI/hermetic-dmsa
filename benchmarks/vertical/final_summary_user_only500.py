"""500 题 Qwen hybrid 上 user-only 同提示模型对照."""

from __future__ import annotations

from typing import Any

from benchmarks.vertical.answer_sensitivity import (
    empty_raw_count,
    truncation_count,
    unknown_answer_count,
)
from benchmarks.vertical.final_summary_evidence import (
    model_evidence_splits,
    recall_from_retrieval,
    unknown_answer_abstention,
)
from benchmarks.vertical.final_summary_metrics import model_entries
from benchmarks.vertical.final_summary_qwen_models import all_model_pairs
from benchmarks.vertical.qa_stats import paired_binary


def user_only_500_summary(
    reports: list[dict[str, Any]], retrieval: dict[str, Any] | None = None
) -> dict[str, Any]:
    """合并同证据报告；不修改原始 artifact，也不跨送达方式构造纯模型结论."""
    valid = [report for report in reports if report.get("runs")]
    if not valid:
        return {}
    runs = [run for report in valid for run in report.get("runs", [])]
    shas = [report.get("run_metadata", {}).get("evidence_sha256") for report in valid]
    system_shas = {run.get("system_prompt_sha256") for run in runs}
    deliveries = {run.get("system_delivery") for run in runs}
    max_tokens = {run.get("max_tokens") for run in runs}
    num_ctx = {run.get("num_ctx") for run in runs}
    stop_values = {bool(run.get("stop_at_newline", False)) for run in runs}
    record_counts = {run.get("record_count") for run in runs}
    question_sets = [
        {str(row.get("question_id")) for row in run.get("rows", [])} for run in runs
    ]
    same_question_ids = bool(question_sets) and all(
        ids == question_sets[0] for ids in question_sets[1:]
    )
    combined = {**valid[0], "runs": runs}
    recall = recall_from_retrieval(retrieval or {}, "hybrid", "5")
    unknown_gates = {
        str(run.get("spec", {}).get("label")): unknown_answer_abstention(
            run.get("rows", []),
            next(iter(run.get("metrics", {}).get("overall", {})), ""),
            recall,
        )
        for run in runs
    }
    truncation = {
        str(run.get("spec", {}).get("label")): {
            "truncated": truncation_count(run)[0],
            "compared_answered_with_raw": truncation_count(run)[1],
            "empty_raw": empty_raw_count(run),
            "unknown_answer": unknown_answer_count(run),
            "token_limit": run.get("max_tokens"),
        }
        for run in runs
    }
    return {
        "record_count": runs[0].get("record_count"),
        "error_count": sum(int(run.get("error_count") or 0) for run in runs),
        "evidence_sha256": shas[0] if shas else None,
        "evidence_sha256_by_report": shas,
        "same_evidence_sha256": bool(shas and all(sha == shas[0] for sha in shas)),
        "same_system_prompt_sha256": len(system_shas) == 1 and None not in system_shas,
        "same_delivery": len(deliveries) == 1 and "embedded_user_only" in deliveries,
        "same_max_tokens": len(max_tokens) == 1 and None not in max_tokens,
        "same_num_ctx": len(num_ctx) == 1 and None not in num_ctx,
        "same_stop_at_newline": len(stop_values) == 1,
        "stop_at_newline": sorted(stop_values),
        "same_record_count": len(record_counts) == 1 and None not in record_counts,
        "same_question_ids": same_question_ids,
        "record_counts": sorted(int(item) for item in record_counts if item is not None),
        "deliveries": sorted(str(item) for item in deliveries),
        "models": model_entries(combined),
        "truncation": truncation,
        "unknown_answer_gates": unknown_gates,
        "all_pair_tests": all_model_pairs(runs),
        "question_type_pair_first_two": question_type_pair_4b_32b(runs),
        "evidence_splits": model_evidence_splits(combined, recall),
        "note": "500 题全量；同证据、同 max_tokens、同 user-only 指令才是纯模型配对。",
    }


def question_type_pair_4b_32b(runs: list[dict[str, Any]]) -> dict[str, Any]:
    """按题型比较前两个 run；样本少且未校正，仅作探索性分解."""
    if len(runs) < 2:
        return {}
    baseline, candidate = runs[0], runs[1]
    base_arm = next(iter(baseline.get("metrics", {}).get("overall", {})), "")
    candidate_arm = next(iter(candidate.get("metrics", {}).get("overall", {})), "")
    if not base_arm or not candidate_arm:
        return {}
    base_rows = {str(row["question_id"]): row for row in baseline.get("rows", [])}
    grouped: dict[str, list[dict[str, Any]]] = {}
    for row in candidate.get("rows", []):
        base = base_rows.get(str(row["question_id"]))
        if not base or base_arm not in base.get("arms", {}):
            continue
        if candidate_arm not in row.get("arms", {}):
            continue
        item = {
            "question_type": row.get("question_type"),
            "arms": {
                "baseline": base["arms"][base_arm],
                "candidate": row["arms"][candidate_arm],
            },
        }
        grouped.setdefault(str(row.get("question_type")), []).append(item)
    return {
        question_type: paired_binary(rows, "baseline", "candidate", "substring")
        for question_type, rows in sorted(grouped.items())
    }


def user_only_500_markdown(block: dict[str, Any]) -> list[str]:
    """渲染 500 题模型表、配对检验和可比性警告."""
    if not block:
        return []
    stop = block.get("stop_at_newline") or []
    decoding = "stop at newline" if stop == [True] else "free generation"
    lines = [
        "",
        f"### Same 500 Qwen hybrid evidence, user-only forced answer ({decoding})",
        "",
        "| Label | model | delivery | e2e | F1 | errors | truncated | empty | UNKNOWN |",
        "|---|---|---|---:|---:|---:|---:|---:|---:|",
    ]
    truncation = block.get("truncation") or {}
    for model in block.get("models", []):
        truncated = truncation.get(model.get("label"), {})
        lines.append(
            f"| {model.get('label')} | {model.get('model')} | "
            f"{model.get('system_delivery')} | {model.get('end_to_end_accuracy')} | "
            f"{model.get('mean_f1')} | {model.get('error_count')} | "
            f"{truncated.get('truncated')}/{truncated.get('compared_answered_with_raw')} "
            f"@ {truncated.get('token_limit')} | {truncated.get('empty_raw')} | "
            f"{truncated.get('unknown_answer')} |"
        )
    unknown_gates = block.get("unknown_answer_gates") or {}
    for label, gate in unknown_gates.items():
        lines.append(
            f"UNKNOWN gate {label}: n={gate.get('unknown_answer_cases')}, "
            f"correct-on-miss={gate.get('correct_unknown_on_miss')}, "
            f"false-on-hit={gate.get('false_unknown_on_hit')}, "
            f"P={gate.get('unknown_precision')}, "
            f"R={gate.get('unknown_recall_on_miss')}, "
            f"answer-on-miss={gate.get('answer_rate_on_miss')}, "
            f"empty-on-miss={gate.get('empty_on_miss')}."
        )
    for test in block.get("all_pair_tests", []):
        values = test.get("substring") or {}
        f1 = test.get("f1_bootstrap") or {}
        lines.append(
            f"\npair {test.get('label')} vs {test.get('baseline')}: "
            f"candidate-only={values.get('arm_only_success')}, "
            f"baseline-only={values.get('base_only_success')}, "
            f"p={values.get('mcnemar_p_exact_two_sided')}; "
            f"F1 Δ={f1.get('mean_f1_delta')} "
            f"95% CI [{f1.get('ci95_low')}, {f1.get('ci95_high')}]; "
            f"same-delivery={test.get('same_prompt_delivery')}, "
            f"same-system-SHA={test.get('same_system_prompt_sha256')}, "
            f"same-max-tokens={test.get('same_max_tokens')}, "
            f"same-num-ctx={test.get('same_num_ctx')}."
        )
    by_type = block.get("question_type_pair_first_two") or {}
    if by_type:
        lines.append("\nBy question type (first two runs; exploratory, uncorrected):")
        for question_type, test in by_type.items():
            lines.append(
                f"- {question_type}: n={test.get('paired_cases')}, "
                f"baseline-only={test.get('base_only_success')}, "
                f"candidate-only={test.get('arm_only_success')}, "
                f"p={test.get('mcnemar_p_exact_two_sided')}."
            )
    lines.append(
        f"same-evidence-SHA={block.get('same_evidence_sha256')}, "
        f"same-system-prompt-SHA={block.get('same_system_prompt_sha256')}, "
        f"same-max-tokens={block.get('same_max_tokens')}, "
        f"same-num-ctx={block.get('same_num_ctx')}, "
        f"same-stop-newline={block.get('same_stop_at_newline')}, "
        f"record-counts={block.get('record_counts')}, "
        f"errors={block.get('error_count')}. 探索性配对未做多重比较校正。"
    )
    if len(truncation) > 1 and len(
        {(item.get("truncated"), item.get("token_limit")) for item in truncation.values()}
    ) > 1:
        lines.append(
            "WARNING: 各模型达到输出上限的比例不同；F1/全文差异不能直接解释为纯推理能力。"
        )
    if not all(
        block.get(key)
        for key in (
            "same_evidence_sha256",
            "same_system_prompt_sha256",
            "same_delivery",
            "same_max_tokens",
            "same_num_ctx",
            "same_stop_at_newline",
            "same_record_count",
            "same_question_ids",
        )
    ):
        lines.append("WARNING: 上述条件不完全一致，不能解释为纯模型效应。")
    return lines
