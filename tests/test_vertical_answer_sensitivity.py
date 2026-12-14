"""答案抽取敏感性的正常、弃答跳过与空输入测试."""

from __future__ import annotations

from typing import Any

from benchmarks.vertical.answer_sensitivity import (
    empty_raw_count,
    extraction_sensitivity,
    reports_extraction_sensitivity,
    truncation_count,
    unknown_answer_count,
)


def _run(values: dict[str, Any], *, gold: Any = None) -> dict[str, Any]:
    """构造单题模型 run。"""
    if gold is None:
        gold = ["Delta"]
    return {
        "spec": {"label": "m"},
        "rows": [
            {
                "question_id": "q1",
                "gold_answer": gold,
                "arms": {"a": values},
            }
        ],
        "metrics": {"overall": {"a": {}}},
    }


def test_tail_and_full_raw_can_recover_missed_first_line() -> None:
    """正常路径：首行未命中但末尾/全文命中时分别计数."""
    run = _run(
        {
            "abstained": False,
            "answer_raw": "Let me think.\nFinal answer: Delta",
            "substring": False,
            "eval_tokens": 128,
        }
    )
    result = extraction_sensitivity(run)
    assert result["compared_answered_with_raw"] == 1
    assert result["truncated_at_128_tokens"] == 1
    assert result["extracted_accuracy"] == 0.0
    assert result["tail_accuracy"] == 1.0
    assert result["full_raw_substring_upper_bound"] == 1.0
    assert result["tail_only_hits_vs_extracted"] == 1


def test_abstained_or_missing_raw_is_skipped() -> None:
    """边界：弃答与缺 answer_raw 不进入分母."""
    abstained = _run(
        {"abstained": True, "answer_raw": "Delta", "substring": True}
    )
    result = extraction_sensitivity(abstained)
    assert result["compared_answered_with_raw"] == 0
    assert result["tail_accuracy"] is None
    missing = _run({"abstained": False, "substring": True})
    assert extraction_sensitivity(missing)["compared_answered_with_raw"] == 0


def test_empty_raw_and_truncation_follow_actual_token_limit() -> None:
    """边界：空白 raw 单独计数；截断按 run.max_tokens 而非固定 128."""
    run = _run({"answer_raw": "   ", "abstained": False, "eval_tokens": 1})
    assert empty_raw_count(run) == 1
    assert truncation_count(run) == (0, 1)
    run["max_tokens"] = 1
    assert truncation_count(run) == (1, 1)
    assert empty_raw_count(_run({"answer_raw": "", "abstained": True})) == 0
    assert unknown_answer_count(_run({"answer": "UNKNOWN", "abstained": False})) == 1


def test_reports_flatten_runs_and_empty_input() -> None:
    """正常路径：多 run 展开；空报告不产生伪造条目."""
    report = {"runs": [_run({"abstained": False, "answer_raw": "Delta", "substring": True})]}
    entries = reports_extraction_sensitivity([report])
    assert len(entries) == 1
    assert entries[0]["full_raw_substring_upper_bound"] == 1.0
    assert reports_extraction_sensitivity([{"runs": []}]) == []
