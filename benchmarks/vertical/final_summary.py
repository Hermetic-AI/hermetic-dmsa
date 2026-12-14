"""汇总垂直评测结论（只读结果，不调用模型），输出 JSON + Markdown.

数字均来自落盘结果；``official_score`` 恒为 ``None``。judge 没有双人
标注一致率时明确标记为不采信，所有指标都是本地代理指标。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, TypeAlias

from benchmarks.vertical import final_summary_sections as sections
from benchmarks.vertical.answer_sensitivity import (
    reports_extraction_sensitivity,
    sensitivity_markdown,
)
from benchmarks.vertical.final_summary_cli import build_parser
from benchmarks.vertical.final_summary_combinations import (
    combination_markdown,
    combination_summary,
)
from benchmarks.vertical.final_summary_definitions import metric_definitions
from benchmarks.vertical.final_summary_evidence import (
    evidence_split_markdown,
    sparse_recall_from_qa,
)
from benchmarks.vertical.final_summary_frontier import frontier_markdown, frontier_summary
from benchmarks.vertical.final_summary_gate import gate_metrics_from_qa, score_gate_evidence
from benchmarks.vertical.final_summary_inputs import summary_inputs
from benchmarks.vertical.final_summary_metrics import pick_metrics
from benchmarks.vertical.final_summary_models import build_model_evidence
from benchmarks.vertical.final_summary_objective import (
    objective_audit,
    objective_markdown,
)
from benchmarks.vertical.final_summary_preference_gate import (
    preference_and_gate_sections,
)
from benchmarks.vertical.final_summary_prior import build_prior_evidence
from benchmarks.vertical.final_summary_prompts import (
    embedded_prompt_section,
    prompt_delivery_blocks,
    prompt_delivery_notes,
    strict_unknown_section,
)
from benchmarks.vertical.final_summary_qa import (
    hybrid_qa_values,
    hybrid_vs_sparse_pair,
    qa_overview_markdown,
    qa_summary,
)
from benchmarks.vertical.final_summary_qwen import qwen_markdown, qwen_summary
from benchmarks.vertical.final_summary_qwen_models import (
    qwen_diagnostic_entries,
    qwen_diagnostic_markdown,
    qwen_model_markdown,
    qwen_model_summary,
    qwen_pair_notes,
)
from benchmarks.vertical.final_summary_sequence import sequence_ab_summary
from benchmarks.vertical.final_summary_strict500 import (
    strict_500_markdown,
    strict_500_pair,
    strict_500_summary,
)
from benchmarks.vertical.final_summary_user_only500 import (
    user_only_500_markdown,
    user_only_500_summary,
)
from benchmarks.vertical.oracle_summary import oracle_blocks, oracle_markdown
from benchmarks.vertical.token_budget_summary import token_budget_markdown, token_budget_summary
from dmsa.observability import get_logger, setup_logging

Json: TypeAlias = dict[str, Any]
_logger = get_logger("benchmarks.vertical.final_summary")


def summarize(
    qa_v2: Json,
    retrieval: Json,
    hybrid_qa: Json,
    model_compare: Json,
    forced_compare: Json,
    gate_sweep: Json,
    qa_sequence: Json | None = None,
    judge_evaluation: Json | None = None,
    extra_model_compares: list[Json] | None = None,
    prior_compares: list[Json] | None = None,
    strict_unknown_compare: Json | None = None,
    embedded_controls_compare: Json | None = None,
    ollama_provenance: Json | None = None,
    strict_500_compare: Json | None = None,
    forced_500_embedded: Json | None = None,
    preference_calibration: Json | None = None,
    qwen_retrieval: Json | None = None,
    qwen_qa: Json | None = None,
    qwen_model_compare: Json | None = None,
    token_512_compare: Json | None = None,
    oracle_4b: Json | None = None,
    oracle_chunk_4b: Json | None = None,
    oracle_chunk_evidence_rows: list[Json] | None = None,
    qwen_hybrid_4b_512: Json | None = None,
    qwen_model_extras: list[Json] | None = None,
    qwen_diagnostic_reports: list[Json] | None = None,
    score_gate_sweep: Json | None = None,
    qwen_score_gate_sweep: Json | None = None,
    gate_frontier_sparse: Json | None = None,
    gate_frontier_qwen_hybrid: Json | None = None,
    gate_combination_qwen: Json | None = None,
    gate_combination_sparse: Json | None = None,
    user_only_500_reports: list[Json] | None = None,
    user_only_500_stop_reports: list[Json] | None = None,
) -> Json:
    """从各结果文件提炼结构化结论."""
    qa, arms = qa_summary(qa_v2)
    retrieval_overall = retrieval.get("metrics", {}).get("overall", {})
    retrieval_by_type = retrieval.get("metrics", {}).get("by_question_type", {})
    hybrid_values, hy_arm = hybrid_qa_values(hybrid_qa)
    significance = hybrid_vs_sparse_pair(qa_v2, hybrid_qa, hy_arm)

    extra_reports = extra_model_compares or []
    models, forced_models, model_pairs, evidence_splits = build_model_evidence(
        model_compare, forced_compare, extra_reports, sparse_recall_from_qa(qa_v2)
    )
    # 先验是强制作答；记忆侧也取强制作答报告，避免弃答选择效应。
    prior_models, prior_pairs = build_prior_evidence(
        prior_compares or [], list(forced_compare.get("runs", []))
    )
    strict_block, embedded_block = prompt_delivery_blocks(
        qa_v2,
        forced_compare,
        strict_unknown_compare,
        embedded_controls_compare,
        ollama_provenance,
    )
    strict_500_block = strict_500_summary(strict_500_compare, qa_v2)
    if strict_500_block:
        strict_500_block["pair_vs_forced_embedded"] = strict_500_pair(
            forced_500_embedded, strict_500_compare
        )
    sweep_metrics = gate_metrics_from_qa(qa_v2, arms, gate_sweep)
    sequence: Json = {}
    if qa_sequence:
        sequence = sequence_ab_summary(qa_sequence, date_report=qa_v2)
    result: Json = {
        "official_score": None,
        "scope": "LongMemEval-S 500 题；本地代理指标，非官方 LLM judge 或竞赛成绩",
        "metric_definitions": metric_definitions(),
        "qa_v2": qa,
        "retrieval": {
            arm: {
                key: values.get(key)
                for key in ("recall_any@1", "recall_any@5", "recall_all@5", "mrr")
            }
            for arm, values in retrieval_overall.items()
        },
        "retrieval_by_type_r5": {
            question_type: {arm: values.get("recall_any@5") for arm, values in arms.items()}
            for question_type, arms in retrieval_by_type.items()
        },
        "hybrid_qa": hybrid_values,
        "hybrid_vs_sparse_mcnemar": significance,
        "model_compare_120": models,
        "forced_answer_compare_120": forced_models,
        "forced_model_pair_tests": model_pairs,
        "model_evidence_splits_120": evidence_splits,
        "answer_extraction_sensitivity": reports_extraction_sensitivity(
            [
                model_compare,
                forced_compare,
                *extra_reports,
                qwen_model_compare,
                *(qwen_model_extras or []),
                qwen_qa,
                qwen_hybrid_4b_512,
                *(qwen_diagnostic_reports or []),
                hybrid_qa,
                *(user_only_500_reports or []),
                *(user_only_500_stop_reports or []),
            ]
        ),
        "prior_compare_120": prior_models,
        "prior_vs_memory_paired": prior_pairs,
        "strict_unknown_prompt_120": strict_block,
        "embedded_prompt_controls_120": embedded_block,
        "strict_unknown_prompt_500": strict_500_block,
        "sequence_ab": sequence,
        "judge_evaluation": judge_evaluation,
        "preference_embedding_calibration": preference_calibration,
        "qwen3_tei": qwen_summary(qwen_retrieval, qwen_qa, qa_v2),
        "qwen_hybrid_models_120": qwen_model_summary(
            qwen_model_compare,
            qwen_retrieval,
            forced_compare,
            qwen_model_extras,
            ollama_provenance,
        ),
        "qwen_prompt_diagnostics": qwen_diagnostic_entries(qwen_diagnostic_reports or []),
        "token_budget_512_diagnostic": token_budget_summary(forced_compare, token_512_compare),
        "qwen_hybrid_token_512_diagnostic": token_budget_summary(
            qwen_model_compare, qwen_hybrid_4b_512, evidence_arm="hybrid_evidence"
        ),
        **oracle_blocks(oracle_4b, oracle_chunk_4b, forced_compare, oracle_chunk_evidence_rows),
        "gate_sweep": {
            arm: pick_metrics({"overall": {arm: values}}, arm)
            for arm, values in sweep_metrics.items()
        },
        "score_gate_e2e": score_gate_evidence(score_gate_sweep),
        "qwen_score_gate_e2e": score_gate_evidence(qwen_score_gate_sweep),
        "gate_frontier_sparse": frontier_summary(gate_frontier_sparse),
        "gate_frontier_qwen_hybrid": frontier_summary(gate_frontier_qwen_hybrid),
        "gate_combination_qwen": combination_summary(gate_combination_qwen),
        "gate_combination_sparse": combination_summary(gate_combination_sparse),
        "user_only_500_models": user_only_500_summary(
            user_only_500_reports or [], qwen_retrieval
        ),
        "user_only_500_stop_models": user_only_500_summary(
            user_only_500_stop_reports or [], qwen_retrieval
        ),
        "notes": sections.build_notes(sequence, judge_evaluation, prior_models, qa),
    }
    result["notes"].extend(qwen_pair_notes(result["qwen_hybrid_models_120"]))
    result["notes"].extend(prompt_delivery_notes(embedded_block, strict_500_block))
    result["objective_audit"] = objective_audit(result)
    return result


def render_markdown(summary: Json) -> str:
    """渲染紧凑结论表."""
    lines = qa_overview_markdown(summary)
    lines.extend(sections.model_sections(summary))
    lines.extend(evidence_split_markdown(summary))
    lines.extend(strict_unknown_section(summary))
    lines.extend(embedded_prompt_section(summary))
    lines.extend(strict_500_markdown(summary.get("strict_unknown_prompt_500", {})))
    lines.extend(sensitivity_markdown(summary.get("answer_extraction_sensitivity", [])))
    lines.extend(preference_and_gate_sections(summary))
    lines.extend(frontier_markdown(summary.get("gate_frontier_sparse", {})))
    lines.extend(frontier_markdown(summary.get("gate_frontier_qwen_hybrid", {})))
    lines.extend(combination_markdown(summary.get("gate_combination_qwen", {})))
    lines.extend(combination_markdown(summary.get("gate_combination_sparse", {})))
    lines.extend(sections.sequence_and_judge_sections(summary))
    lines.extend(qwen_markdown(summary))
    lines.extend(qwen_model_markdown(summary.get("qwen_hybrid_models_120", {})))
    lines.extend(qwen_diagnostic_markdown(summary.get("qwen_prompt_diagnostics", [])))
    lines.extend(user_only_500_markdown(summary.get("user_only_500_models", {})))
    lines.extend(user_only_500_markdown(summary.get("user_only_500_stop_models", {})))
    lines.extend(token_budget_markdown(summary.get("token_budget_512_diagnostic", {})))
    lines.extend(token_budget_markdown(summary.get("qwen_hybrid_token_512_diagnostic", {})))
    lines.extend(oracle_markdown(summary.get("oracle_gold_session_120", {})))
    lines.extend(oracle_markdown(summary.get("oracle_gold_chunk_120", {})))
    lines.extend(objective_markdown(summary.get("objective_audit", [])))
    lines.extend(["", "## Notes", ""])
    lines.extend(f"- {note}" for note in summary["notes"])
    return "\n".join(lines) + "\n"


def main() -> int:
    """读取结果并输出汇总."""
    parser = build_parser()
    args = parser.parse_args()
    setup_logging(level="INFO", fmt="text")
    summary = summarize(**summary_inputs(args))
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    output.with_suffix(".md").write_text(render_markdown(summary), encoding="utf-8")
    _logger.info("final summary written", json=str(output))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
