"""最终汇总 CLI 的输入装配；按 ``summarize`` 参数名返回关键字."""

from __future__ import annotations

import argparse
from typing import Any

from benchmarks.vertical.answer_replay import load_evidence
from benchmarks.vertical.final_summary_cli import load_result, optional


def summary_inputs(args: argparse.Namespace) -> dict[str, Any]:
    """加载所有可选报告；缺失路径保持 None，不伪造空结果."""
    return {
        "qa_v2": load_result(args.qa_v2),
        "retrieval": load_result(args.retrieval),
        "hybrid_qa": load_result(args.hybrid_qa),
        "model_compare": load_result(args.model_compare),
        "forced_compare": load_result(args.forced_compare),
        "gate_sweep": load_result(args.gate_sweep),
        "qa_sequence": optional(args.qa_sequence),
        "judge_evaluation": optional(args.judge_evaluation),
        "extra_model_compares": [load_result(path) for path in args.extra_model_compare],
        "prior_compares": [load_result(path) for path in args.prior_compare],
        "strict_unknown_compare": optional(args.strict_unknown_compare),
        "embedded_controls_compare": optional(args.embedded_controls_compare),
        "ollama_provenance": optional(args.ollama_provenance),
        "strict_500_compare": optional(args.strict_500_compare),
        "forced_500_embedded": optional(args.forced_500_embedded),
        "preference_calibration": optional(args.preference_calibration),
        "qwen_retrieval": optional(args.qwen_retrieval),
        "qwen_qa": optional(args.qwen_qa),
        "qwen_model_compare": optional(args.qwen_model_compare),
        "token_512_compare": optional(args.token_512_compare),
        "oracle_4b": optional(args.oracle_4b),
        "oracle_chunk_4b": optional(args.oracle_chunk_4b),
        "oracle_chunk_evidence_rows": (
            load_evidence(args.oracle_chunk_evidence) if args.oracle_chunk_evidence else None
        ),
        "qwen_hybrid_4b_512": optional(args.qwen_hybrid_4b_512),
        "qwen_model_extras": [load_result(path) for path in args.qwen_model_extra],
        "qwen_diagnostic_reports": [
            load_result(path)
            for path in [*args.qwen_prompt_diagnostic, *args.qwen_prompt_diagnostic_512]
        ],
        "score_gate_sweep": optional(args.score_gate_sweep),
        "qwen_score_gate_sweep": optional(args.qwen_score_gate_sweep),
        "gate_frontier_sparse": optional(args.gate_frontier_sparse),
        "gate_frontier_qwen_hybrid": optional(args.gate_frontier_qwen_hybrid),
        "gate_combination_qwen": optional(args.gate_combination_qwen),
        "gate_combination_sparse": optional(args.gate_combination_sparse),
        "user_only_500_reports": [
            load_result(path) for path in args.user_only_500_report
        ],
        "user_only_500_stop_reports": [
            load_result(path) for path in args.user_only_500_stop_report
        ],
    }
