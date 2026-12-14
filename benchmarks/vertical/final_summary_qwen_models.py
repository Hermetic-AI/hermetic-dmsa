"""Qwen hybrid 冻结证据上的模型对照与 sparse→hybrid 回答层配对."""

from __future__ import annotations

from typing import Any

from benchmarks.vertical.answer_sensitivity import truncation_count
from benchmarks.vertical.final_summary_evidence import (
    model_evidence_splits,
    recall_from_retrieval,
)
from benchmarks.vertical.final_summary_metrics import model_entries
from benchmarks.vertical.final_summary_models import forced_pair_comparisons
from benchmarks.vertical.qa_stats import paired_binary, paired_f1_bootstrap


def _only_arm(row: dict[str, Any]) -> str:
    """取单行唯一臂名；多臂或空行返回空字符串."""
    arms = row.get("arms", {})
    return next(iter(arms), "") if len(arms) == 1 else ""


def _retrieval_arm_pair(sparse_run: dict[str, Any], hybrid_run: dict[str, Any]) -> dict[str, Any]:
    """在相同 120 题上比较 4B 的 sparse 证据与 Qwen hybrid 证据."""
    sparse_rows = {row["question_id"]: row for row in sparse_run.get("rows", [])}
    paired: list[dict[str, Any]] = []
    for row in hybrid_run.get("rows", []):
        base = sparse_rows.get(row["question_id"])
        sparse_arm = _only_arm(base or {})
        hybrid_arm = _only_arm(row)
        if not base or not sparse_arm or not hybrid_arm:
            continue
        paired.append(
            {
                "question_type": row.get("question_type"),
                "arms": {
                    "sparse": base["arms"][sparse_arm],
                    "hybrid": row["arms"][hybrid_arm],
                },
            }
        )
    return {
        "paired_cases": len(paired),
        "substring": paired_binary(paired, "sparse", "hybrid", "substring"),
        "f1_bootstrap": paired_f1_bootstrap(paired, "sparse", "hybrid"),
        "comparison_note": "同一批题与同一回答模型，但检索证据不同；不是同证据 SHA 对照。",
    }


def _delivery_mode(run: dict[str, Any], provenance: dict[str, Any]) -> str:
    """区分 user-only、双份 embedded、chat_role 与旧模板 dropped."""
    stored = run.get("system_delivery")
    if stored:
        return str(stored)
    if run.get("embed_system_in_prompt"):
        return "embedded_plus_chat_role"
    model = str(run.get("spec", {}).get("model") or "")
    info = (provenance.get("models") or {}).get(model) or {}
    if info.get("system_role_rendered") is False:
        return "dropped"
    return "chat_role" if info else "unknown_chat_role"


def all_model_pairs(
    runs: list[dict[str, Any]], provenance: dict[str, Any] | None = None
) -> list[dict[str, Any]]:
    """按 run 顺序计算所有尺寸两两配对；报告 SHA 由调用方统一审计."""
    prompt_info = provenance or {}
    results: list[dict[str, Any]] = []
    for base_index, baseline in enumerate(runs):
        base_rows = {
            str(row["question_id"]): row for row in baseline.get("rows", [])
        }
        base_label = baseline.get("spec", {}).get("label")
        base_arm = next(iter(baseline.get("metrics", {}).get("overall", {})), "")
        base_values = baseline.get("metrics", {}).get("overall", {}).get(base_arm, {})
        for candidate in runs[base_index + 1 :]:
            candidate_arm = next(
                iter(candidate.get("metrics", {}).get("overall", {})), ""
            )
            rows: list[dict[str, Any]] = []
            for row in candidate.get("rows", []):
                base = base_rows.get(str(row["question_id"]))
                if not base or base_arm not in base.get("arms", {}):
                    continue
                if candidate_arm not in row.get("arms", {}):
                    continue
                rows.append(
                    {
                        "question_type": row.get("question_type"),
                        "arms": {
                            "baseline": base["arms"][base_arm],
                            "candidate": row["arms"][candidate_arm],
                        },
                    }
                )
            candidate_values = candidate.get("metrics", {}).get("overall", {}).get(
                candidate_arm, {}
            )
            test = paired_binary(rows, "baseline", "candidate", "substring")
            base_delivery = _delivery_mode(baseline, prompt_info)
            candidate_delivery = _delivery_mode(candidate, prompt_info)
            base_system_sha = baseline.get("system_prompt_sha256")
            candidate_system_sha = candidate.get("system_prompt_sha256")
            results.append(
                {
                    "label": candidate.get("spec", {}).get("label"),
                    "baseline": base_label,
                    "baseline_prompt_delivery": base_delivery,
                    "candidate_prompt_delivery": candidate_delivery,
                    "same_prompt_delivery": base_delivery == candidate_delivery,
                    "same_system_prompt_sha256": (
                        base_system_sha == candidate_system_sha
                        if base_system_sha and candidate_system_sha
                        else None
                    ),
                    "same_max_tokens": baseline.get("max_tokens")
                    == candidate.get("max_tokens"),
                    "same_num_ctx": baseline.get("num_ctx") == candidate.get("num_ctx"),
                    "same_stop_at_newline": bool(baseline.get("stop_at_newline", False))
                    == bool(candidate.get("stop_at_newline", False)),
                    "prompt_delivery_note": (
                        "同提示送达方式"
                        if base_delivery == candidate_delivery
                        else "system 送达方式不同，不能解释为纯模型对照"
                    ),
                    "paired_cases": len(rows),
                    "accuracy_delta": round(
                        float(candidate_values.get("end_to_end_accuracy") or 0.0)
                        - float(base_values.get("end_to_end_accuracy") or 0.0),
                        4,
                    ),
                    "mean_f1_delta": round(
                        float(candidate_values.get("mean_f1") or 0.0)
                        - float(base_values.get("mean_f1") or 0.0),
                        4,
                    ),
                    "substring": test,
                    "f1_bootstrap": paired_f1_bootstrap(rows, "baseline", "candidate"),
                    "significance_note": "探索性两两比较，未做多重比较校正",
                }
            )
    return results


def qwen_diagnostic_entries(reports: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    """将提示/预算诊断报告压缩成模型条目，不参与主配对."""
    result = []
    for report in reports:
        entries = model_entries(report)
        for run, entry in zip(report.get("runs", []), entries, strict=True):
            truncated, compared = truncation_count(run)
            entry.update(max_tokens=run.get("max_tokens"), truncated=truncated,
                          compared_answered_with_raw=compared)
        result.append(entries)
    return result


def qwen_model_summary(
    report: dict[str, Any] | None,
    retrieval: dict[str, Any] | None,
    sparse_forced: dict[str, Any],
    extra_reports: list[dict[str, Any]] | None = None,
    prompt_provenance: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """汇总 Qwen hybrid 同证据模型对照；追加报告不修改原始 artifact."""
    if not report or not report.get("runs"):
        return {}
    extras = extra_reports or []
    reports = [report, *extras]
    runs = [run for item in reports for run in item.get("runs", [])]
    combined = {**report, "runs": runs}
    recall = recall_from_retrieval(retrieval or {}, "hybrid", "5")
    first_run = report["runs"][0]
    sparse_run = (sparse_forced.get("runs") or [None])[0]
    retrieval_pair = _retrieval_arm_pair(sparse_run, first_run) if sparse_run else {}
    shas = [item.get("run_metadata", {}).get("evidence_sha256") for item in reports]
    return {
        "evidence_sha256": report.get("run_metadata", {}).get("evidence_sha256"),
        "evidence_sha256_by_report": shas,
        "all_reports_same_evidence_sha256": bool(shas and all(sha == shas[0] for sha in shas)),
        "record_count": first_run.get("record_count"),
        "error_count": sum(int(run.get("error_count") or 0) for run in runs),
        "models": model_entries(combined),
        "forced_pair_tests": forced_pair_comparisons(report, extras),
        "all_pair_tests": all_model_pairs(runs, prompt_provenance),
        "evidence_splits": model_evidence_splits(combined, recall),
        "retrieval_arm_pair_4b": retrieval_pair,
    }


def qwen_pair_notes(block: dict[str, Any]) -> list[str]:
    """把 32B 关键比较写入 notes，同时保留未校正和区间跨零限制."""
    if not block:
        return []
    notes: list[str] = []
    for test in block.get("all_pair_tests", []):
        if "32b" not in str(test.get("label")):
            continue
        values = test.get("substring") or {}
        f1 = test.get("f1_bootstrap") or {}
        notes.append(
            f"32B vs {test.get('baseline')}: 正确率 Δ={test.get('accuracy_delta')}, "
            f"p={values.get('mcnemar_p_exact_two_sided')}, "
            f"F1 Δ={f1.get('mean_f1_delta')} "
            f"95% CI [{f1.get('ci95_low')}, {f1.get('ci95_high')}]；"
            "探索性两两比较未做多重比较校正，不能据此宣称全面优于 4B/14B。"
            + (
                "两者 system 送达方式不同，也不能解释为纯模型效应。"
                if test.get("same_prompt_delivery") is False
                else ""
            )
        )
    if block.get("all_reports_same_evidence_sha256") is False:
        notes.append("追加 Qwen 模型报告的证据 SHA 不一致，禁止合并为同证据结论。")
    return notes


def qwen_diagnostic_markdown(reports: list[list[dict[str, Any]]]) -> list[str]:
    """渲染被排除在主模型配对外的提示/输出预算诊断."""
    rows = [entry for report in reports for entry in report]
    if not rows:
        return []
    lines = [
        "", "### Qwen prompt/output-budget diagnostics (not model-capability pairs)", "",
        "| Label | model | prompt | embedded | e2e | mean F1 | truncated |",
        "|---|---|---|---:|---:|---:|---:|",
    ]
    for row in rows:
        lines.append(
            f"| {row.get('label')} | {row.get('model')} | {row.get('prompt_mode')} | "
            f"{row.get('embed_system_in_prompt')} | {row.get('end_to_end_accuracy')} | "
            f"{row.get('mean_f1')} | {row.get('truncated')}/"
            f"{row.get('compared_answered_with_raw')} @ {row.get('max_tokens')} |"
        )
    lines.append(
        "标准 qwen3:4b 的 128/512-token 运行均有推理截断；"
        "embedded dmsa-eval 4B 只作提示送达诊断，均不进入主跨尺寸配对。"
    )
    return lines


def qwen_model_markdown(block: dict[str, Any]) -> list[str]:
    """渲染 Qwen hybrid 同证据模型表与配对检验."""
    if not block:
        return []
    lines = [
        "",
        "### Same Qwen hybrid evidence, forced answer (120 stratified tasks)",
        "",
        "| Label | e2e acc | mean F1 | hit n / answer acc | miss n / answer acc |",
        "|---|---:|---:|---:|---:|",
    ]
    splits = {
        item.get("label"): item.get("evidence_split", {})
        for item in block.get("evidence_splits", [])
    }
    for model in block.get("models", []):
        split = splits.get(model.get("label"), {})
        hit = split.get("hit", {})
        miss = split.get("miss", {})
        lines.append(
            f"| {model.get('label')} | {model.get('end_to_end_accuracy')} | "
            f"{model.get('mean_f1')} | {hit.get('cases')} / "
            f"{hit.get('answer_accuracy')} | {miss.get('cases')} / "
            f"{miss.get('answer_accuracy')} |"
        )
    for test in block.get("forced_pair_tests", []):
        values = test.get("substring", {})
        lines.append(
            f"\n{test.get('label')} vs {test.get('baseline')}: "
            f"accuracy Δ={test.get('accuracy_delta')}, "
            f"F1 Δ={test.get('mean_f1_delta')}, "
            f"p={values.get('mcnemar_p_exact_two_sided')}, "
            f"same-evidence-SHA={test.get('same_evidence_sha256')}."
        )
    for test in block.get("all_pair_tests", []):
        f1 = test.get("f1_bootstrap") or {}
        values = test.get("substring", {})
        lines.append(
            f"\npair {test.get('label')} vs {test.get('baseline')}: "
            f"candidate-only={values.get('arm_only_success')}, "
            f"baseline-only={values.get('base_only_success')}, "
            f"p={values.get('mcnemar_p_exact_two_sided')}; "
            f"F1 Δ={f1.get('mean_f1_delta')} "
            f"95% CI [{f1.get('ci95_low')}, {f1.get('ci95_high')}] "
            f"same-prompt-delivery={test.get('same_prompt_delivery')}; "
            "(exploratory, no multiplicity correction)."
        )
    pair = block.get("retrieval_arm_pair_4b") or {}
    if pair:
        values = pair.get("substring", {})
        lines.append(
            f"4B Qwen hybrid vs sparse on these {pair.get('paired_cases')} tasks: "
            f"sparse-only={values.get('base_only_success')}, "
            f"hybrid-only={values.get('arm_only_success')}, "
            f"p={values.get('mcnemar_p_exact_two_sided')}."
        )
    return lines
