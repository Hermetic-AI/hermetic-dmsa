"""门前沿汇总压缩、文案与空输入测试."""

from __future__ import annotations

from benchmarks.vertical.final_summary_frontier import (
    frontier_markdown,
    frontier_summary,
    gate_remaining,
)


def _report() -> dict:
    """构造含关键工作点的最小 frontier 报告."""
    return {
        "source_arm": "sparse_evidence",
        "cases": 500,
        "points": [{"threshold": 0.1}, {"threshold": 0.2}],
        "selection_warning": "post-hoc only",
        "baseline": {"threshold": None, "abstain_cases": 0},
        "first_zero_answer_on_miss": {
            "threshold": 0.123456789,
            "abstain_cases": 500,
            "end_to_end_accuracy": 0.0,
        },
        "oracle_all_miss_NOT_DEPLOYABLE": {
            "deployable": False,
            "blocked_cases": 147,
            "end_to_end_accuracy": 0.198,
        },
    }


def test_frontier_summary_compresses_points() -> None:
    """正常路径：只保留关键工作点，不复制完整阈值序列."""
    block = frontier_summary(_report())
    assert block["full_point_count"] == 2
    assert block["first_zero_answer_on_miss"]["abstain_cases"] == 500
    assert block["oracle_all_miss_NOT_DEPLOYABLE"]["blocked_cases"] == 147
    assert "points" not in block


def test_frontier_markdown_formats_threshold_and_oracle() -> None:
    """边界：None 显示 none，长浮点紧凑显示，oracle 标为不可部署."""
    text = "\n".join(frontier_markdown(frontier_summary(_report())))
    assert "| baseline | none | 0 |" in text
    assert "0.123457" in text
    assert "oracle_all_miss_NOT_DEPLOYABLE" in text
    assert "post-hoc only" in text


def test_empty_frontier_and_gate_remaining_without_exact_values() -> None:
    """异常/空输入：不生成表格；缺少精确点时不编造 500/429 等数字."""
    assert frontier_summary(None) == {}
    assert frontier_summary({}) == {}
    assert frontier_markdown({}) == []
    text = gate_remaining({})
    assert "精确阈值前沿" not in text
    assert "qa_runner" in text


def test_gate_remaining_includes_exact_zero_answer_cost() -> None:
    """正常路径：目标审计明确零作答所需弃答数与 e2e."""
    text = gate_remaining(
        {
            "sparse": {"abstain_cases": 500, "end_to_end_accuracy": 0.0},
            "qwen_hybrid": {"abstain_cases": 429, "end_to_end_accuracy": 0.056},
        }
    )
    assert "sparse 零未命中作答需弃答 500/500" in text
    assert "Qwen hybrid 需弃答 429/500" in text
