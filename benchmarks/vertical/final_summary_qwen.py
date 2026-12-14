"""Qwen3-Embedding-0.6B / TEI 稀疏与混合检索的最终汇总段落.

独立于既有 nomic-embed-text 结果，避免把不同嵌入模型混为同一臂；旧结果
原样保留。所有数字仍来自落盘产物，``official_score`` 恒为 null。
"""

from __future__ import annotations

from typing import Any

from benchmarks.vertical.final_summary_evidence import (
    evidence_split,
    recall_from_retrieval,
)
from benchmarks.vertical.final_summary_metrics import PREFERENCE_KEYS, pick_metrics
from benchmarks.vertical.qa_stats import paired_binary, paired_f1_bootstrap
from benchmarks.vertical.retrieval_stats import paired_retrieval

RETRIEVAL_KEYS = ("recall_any@1", "recall_any@5", "recall_all@5", "mrr", "mean_search_ms")


def qwen_summary(
    retrieval: dict[str, Any] | None,
    hybrid_qa: dict[str, Any] | None,
    qa_v2: dict[str, Any],
) -> dict[str, Any]:
    """提取 Qwen3 检索指标、问答指标及相对 sparse 的配对检验."""
    if not retrieval and not hybrid_qa:
        return {}
    result: dict[str, Any] = {
        "embedder": (retrieval or {}).get("run_metadata", {}).get("embedder"),
        "retrieval": {},
        "retrieval_by_type_r5": {},
        "hybrid_qa": {},
        "hybrid_vs_sparse_mcnemar": {},
    }
    if retrieval:
        overall = retrieval.get("metrics", {}).get("overall", {})
        result["retrieval"] = {
            arm: {key: values.get(key) for key in RETRIEVAL_KEYS}
            for arm, values in overall.items()
        }
        by_type = retrieval.get("metrics", {}).get("by_question_type", {})
        result["retrieval_by_type_r5"] = {
            question_type: {
                arm: values.get("recall_any@5") for arm, values in arms.items()
            }
            for question_type, arms in by_type.items()
        }
        result["retrieval_significance"] = paired_retrieval(retrieval.get("rows", []))
    if not hybrid_qa or not hybrid_qa.get("runs"):
        return result
    run = hybrid_qa["runs"][0]
    metrics = run.get("metrics", {})
    overall = metrics.get("overall", {})
    arm = "hybrid_evidence" if "hybrid_evidence" in overall else next(iter(overall), "")
    sparse_arm = "sparse_evidence" if "sparse_evidence" in overall else ""
    result["qa_arms"] = {
        name: pick_metrics(metrics, name) for name in overall
    }
    result["sparse_qa"] = pick_metrics(metrics, sparse_arm) if sparse_arm else {}
    result["hybrid_qa"] = {
        "label": run.get("spec", {}).get("label"),
        **pick_metrics(metrics, arm),
    }
    hybrid_values = overall.get(arm, {})
    if hybrid_values.get("preference"):
        result["hybrid_qa"]["preference"] = {
            key: hybrid_values["preference"].get(key)
            for key in PREFERENCE_KEYS
            if key in hybrid_values["preference"]
        }
    result["run_metadata"] = {
        "record_count": run.get("record_count"),
        "error_count": run.get("error_count"),
        "wall_seconds": run.get("wall_seconds"),
        "prompt_mode": run.get("prompt_mode"),
        "evidence_sha256": hybrid_qa.get("run_metadata", {}).get("evidence_sha256"),
    }
    base_rows = {row["question_id"]: row for row in qa_v2.get("rows", [])}
    paired_rows = []
    for row in run.get("rows", []):
        if sparse_arm:
            if sparse_arm not in row.get("arms", {}) or arm not in row.get("arms", {}):
                continue
            base_values = row["arms"][sparse_arm]
        else:
            base = base_rows.get(row["question_id"])
            if not base or "sparse_evidence" not in base.get("arms", {}):
                continue
            base_values = base["arms"]["sparse_evidence"]
        paired_rows.append(
            {
                "question_type": row.get("question_type"),
                "arms": {
                    "sparse_evidence": base_values,
                    arm: row["arms"][arm],
                },
            }
        )
    if retrieval:
        hybrid_recall = recall_from_retrieval(retrieval, "hybrid", "5")
        result["answer_evidence_split"] = evidence_split(
            run.get("rows", []), arm, hybrid_recall
        )
    if paired_rows:
        result["hybrid_vs_sparse_mcnemar"] = paired_binary(
            paired_rows, "sparse_evidence", arm, "substring"
        )
        result["hybrid_f1_bootstrap_vs_sparse"] = paired_f1_bootstrap(
            paired_rows, "sparse_evidence", arm
        )
        qa_by_type_tests: dict[str, Any] = {}
        for question_type in sorted(
            {str(row["question_type"]) for row in paired_rows if row.get("question_type")}
        ):
            subset = [row for row in paired_rows if row["question_type"] == question_type]
            qa_by_type_tests[question_type] = paired_binary(
                subset, "sparse_evidence", arm, "substring"
            )
        result["qa_significance_by_type"] = qa_by_type_tests
    qa_by_type = metrics.get("by_question_type", {})
    v2_by_type = qa_v2.get("metrics", {}).get("by_question_type", {})
    question_types = sorted(set(qa_by_type) | set(v2_by_type))
    result["qa_by_question_type"] = {}
    for question_type in question_types:
        entry: dict[str, Any] = {}
        sparse_values = v2_by_type.get(question_type, {}).get("sparse_evidence")
        if not sparse_arm and sparse_values:
            entry["sparse_evidence"] = pick_metrics(
                {"overall": {"sparse_evidence": sparse_values}}, "sparse_evidence"
            )
        for name, values in qa_by_type.get(question_type, {}).items():
            entry[name] = pick_metrics({"overall": {name: values}}, name)
        result["qa_by_question_type"][question_type] = entry
    return result


def qwen_markdown(summary: dict[str, Any]) -> list[str]:
    """渲染 Qwen3-TEI 段落；没有结果时返回空列表."""
    qwen = summary.get("qwen3_tei") or {}
    if not qwen:
        return []
    lines = ["", "## Qwen3-Embedding-0.6B / TEI (1024d)", ""]
    if qwen.get("retrieval"):
        lines.extend(
            [
                "| Arm | R@1 | R@5 | all gold@5 | MRR | mean ms |",
                "|---|---:|---:|---:|---:|---:|",
            ]
        )
        for arm, values in qwen["retrieval"].items():
            lines.append(
                f"| {arm} | {values.get('recall_any@1')} | "
                f"{values.get('recall_any@5')} | {values.get('recall_all@5')} | "
                f"{values.get('mrr')} | {values.get('mean_search_ms')} |"
            )
    if qwen.get("hybrid_qa"):
        for arm, values in qwen.get("qa_arms", {}).items():
            lines.append(
                f"QA {values.get('label', qwen['hybrid_qa'].get('label'))} {arm}: "
                f"answered={values.get('answered_rate')}, "
                f"e2e={values.get('end_to_end_accuracy')}, F1={values.get('mean_f1')}."
            )
        split = qwen.get("answer_evidence_split") or {}
        if split:
            hit = split.get("hit", {})
            miss = split.get("miss", {})
            lines.append(
                f"Actual hybrid R@5 evidence split: hit n={hit.get('cases')}, "
                f"answer acc={hit.get('answer_accuracy')}; miss n={miss.get('cases')}, "
                f"answer acc={miss.get('answer_accuracy')}, "
                f"miss e2e={miss.get('end_to_end_accuracy')}."
            )
        test = qwen.get("hybrid_vs_sparse_mcnemar") or {}
        lines.append(
            f"paired vs sparse: sparse-only={test.get('base_only_success')}, "
            f"hybrid-only={test.get('arm_only_success')}, "
            f"p={test.get('mcnemar_p_exact_two_sided')}."
        )
        f1_test = qwen.get("hybrid_f1_bootstrap_vs_sparse") or {}
        if f1_test:
            lines.append(
                f"F1 Δ={f1_test.get('mean_f1_delta')}, "
                f"95% CI [{f1_test.get('ci95_low')}, {f1_test.get('ci95_high')}]."
            )
        by_type = qwen.get("qa_by_question_type") or {}
        if by_type:
            lines.extend(
                [
                    "",
                    "| QA type | sparse e2e | hybrid e2e | hybrid mean F1 | paired p |",
                    "|---|---:|---:|---:|---:|",
                ]
            )
            tests = qwen.get("qa_significance_by_type") or {}
            for question_type, values in by_type.items():
                sparse = values.get("sparse_evidence") or {}
                hybrid = values.get("hybrid_evidence") or {}
                paired = tests.get(question_type) or {}
                lines.append(
                    f"| {question_type} | {sparse.get('end_to_end_accuracy')} | "
                    f"{hybrid.get('end_to_end_accuracy')} | {hybrid.get('mean_f1')} | "
                    f"{paired.get('mcnemar_p_exact_two_sided')} |"
                )
    return lines
