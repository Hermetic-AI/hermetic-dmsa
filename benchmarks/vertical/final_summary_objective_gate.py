"""目标 2 的弃答证据装配；从 objective_audit 拆出以遵守文件行数限制."""

from __future__ import annotations

from typing import Any

from benchmarks.vertical.final_summary_combinations import (
    combination_remaining,
    sparse_combination_remaining,
)
from benchmarks.vertical.final_summary_frontier import gate_remaining


def gate_objective(summary: dict[str, Any], gates: dict[str, Any]) -> dict[str, Any]:
    """返回目标 2 的状态、证据与限制；空可选源不生成伪指标."""
    score_gates = summary.get("score_gate_e2e") or {}
    qwen_score_gates = summary.get("qwen_score_gate_e2e") or {}
    evidence_splits = summary.get("model_evidence_splits_120") or []
    autonomous = [
        {
            "label": item.get("label"),
            "prompt_mode": item.get("prompt_mode"),
            **(item.get("autonomous_abstention") or {}),
        }
        for item in evidence_splits
        if item.get("autonomous_abstention")
    ]
    strict_unknown = summary.get("strict_unknown_prompt_120") or {}
    strict_gates = [
        {
            "label": item.get("label"),
            "prompt_mode": item.get("prompt_mode"),
            **(item.get("autonomous_abstention") or {}),
        }
        for item in strict_unknown.get("evidence_splits", [])
        if item.get("autonomous_abstention")
    ]
    embedded_wrapper = summary.get("embedded_prompt_controls_120") or {}
    embedded_controls = embedded_wrapper.get("controls") or {}
    provenance = embedded_wrapper.get("provenance") or {}
    strict_500 = summary.get("strict_unknown_prompt_500") or {}
    frontier_sparse = summary.get("gate_frontier_sparse") or {}
    frontier_hybrid = summary.get("gate_frontier_qwen_hybrid") or {}
    frontier_zero = {
        name: block.get("first_zero_answer_on_miss") or {}
        for name, block in (("sparse", frontier_sparse), ("qwen_hybrid", frontier_hybrid))
    }
    user_only_stop = summary.get("user_only_500_stop_models") or {}
    combination = summary.get("gate_combination_qwen") or {}
    sparse_combination = summary.get("gate_combination_sparse") or {}
    combination_text = combination_remaining(combination)
    combination_text += sparse_combination_remaining(sparse_combination)
    compressed_gates = {
        name: {
            key: values.get(key)
            for key in (
                "abstain_rate", "answer_rate_on_miss", "wrong_answer_rate_on_miss",
                "end_to_end_accuracy", "safe_outcome_rate",
            )
        }
        for name, values in gates.items()
    }
    evidence = {
        **compressed_gates,
        **({"score_gate_e2e": score_gates} if score_gates else {}),
        **({"qwen_score_gate_e2e": qwen_score_gates} if qwen_score_gates else {}),
        **({"autonomous_model_abstention_120": autonomous} if autonomous else {}),
        **({"strict_unknown_prompt_120": strict_unknown} if strict_unknown else {}),
        **({"strict_unknown_abstention_120": strict_gates} if strict_gates else {}),
        **({"embedded_prompt_controls_120": embedded_controls} if embedded_controls else {}),
        **({"ollama_template_provenance": provenance} if provenance else {}),
        **({"strict_unknown_prompt_500": strict_500} if strict_500 else {}),
        **(
            {"exact_score_frontier_zero_answer": frontier_zero}
            if any(frontier_zero.values()) else {}
        ),
        **(
            {"user_only_stop_unknown_gates": user_only_stop.get("unknown_answer_gates")}
            if user_only_stop else {}
        ),
        **(
            {"retrieval_and_model_unknown_combinations": combination}
            if combination else {}
        ),
        **(
            {"sparse_strict_prompt_combinations": sparse_combination}
            if sparse_combination else {}
        ),
    }
    return {
        "id": 2,
        "action": "abstain gate 与弃答精确率/召回率",
        "status": (
            "evaluated_zero_error_points_have_large_accuracy_cost"
            if gates else "missing"
        ),
        "evidence": evidence,
        "remaining": gate_remaining(frontier_zero, combination_text),
    }
