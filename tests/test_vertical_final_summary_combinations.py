"""组合门最终汇总的压缩、渲染与缺失输入测试."""

from __future__ import annotations

from benchmarks.vertical.final_summary_combinations import (
    combination_markdown,
    combination_remaining,
    combination_summary,
)


def _report() -> dict:
    """构造含 OR/AND 指标的最小 artifact."""
    return {
        "source_arm": "hybrid_evidence",
        "coverage_threshold": 0.5,
        "score_threshold": 0.042175,
        "same_evidence_sha256": True,
        "same_question_ids": True,
        "same_system_prompt_sha256": True,
        "same_stop_at_newline": True,
        "models": [
            {
                "label": "4b",
                "model": "m4",
                "system_delivery": "embedded_user_only",
                "record_count": 500,
                "signal_overlap": {"unknown_cases": 10, "on_miss": {"unknown": 2}},
                "gates": {
                    "coverage_or_model": {
                        "task_count": 500,
                        "abstain_cases": 71,
                        "end_to_end_accuracy": 0.25,
                        "safe_outcome_rate": 0.28,
                        "substantive_answer_on_miss": 14,
                        "wrong_substantive_on_miss": 14,
                        "empty_on_miss": 0,
                        "uncredited_unknown_on_miss": 0,
                        "abstain_precision": 0.2113,
                        "abstain_recall": 0.5172,
                        "correct_answer_on_hit_lost": 9,
                        "ignored_field": "not exported",
                    },
                    "score_or_model": {
                        "abstain_cases": 253,
                        "end_to_end_accuracy": 0.162,
                        "substantive_answer_on_miss": 9,
                    },
                },
            }
        ],
    }


def test_summary_compacts_metrics_and_markdown_shows_tradeoff() -> None:
    """正常路径：关键字段保留，未知字段不进入汇总，表格含代价."""
    block = combination_summary(_report())
    model = block["models"][0]
    gate = model["gates"]["coverage_or_model"]
    assert gate["substantive_answer_on_miss"] == 14
    assert "ignored_field" not in gate
    text = "\n".join(combination_markdown(block))
    assert "coverage<0.5" in text
    assert "coverage_or_model" in text
    assert "| 14 | 14 | 0 | 0 |" in text
    assert "coverage∩UNKNOWN" in text
    assert "same-evidence-SHA=True" in text
    remaining = combination_remaining(block)
    assert "coverage+UNKNOWN 未命中实质作答 14" in remaining
    assert "score+UNKNOWN 未命中实质作答 9" in remaining


def test_empty_and_missing_gate_values_do_not_invent_results() -> None:
    """边界：无报告、空模型或缺门时不生成表格或结论."""
    assert combination_summary(None) == {}
    assert combination_summary({}) == {}
    assert combination_markdown({}) == []
    assert combination_remaining({}) == ""
    block = combination_summary({"models": [{"label": "empty", "gates": {}}]})
    assert block["models"][0]["gates"] == {}
    assert combination_markdown(block)
    assert combination_remaining(block).startswith("empty:")


def test_objective_remaining_contains_combination_only_when_present() -> None:
    """集成边界：目标 2 文案可追加组合结果，空输入保持原行为."""
    from benchmarks.vertical.final_summary_frontier import gate_remaining

    assert gate_remaining({}) == gate_remaining({}, "")
    text = gate_remaining({}, "组合结论。")
    assert "组合结论。" in text
