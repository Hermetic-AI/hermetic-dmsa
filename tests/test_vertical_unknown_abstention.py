"""force_answer 下首行 UNKNOWN 的独立弃答指标测试."""

from __future__ import annotations

from benchmarks.vertical.final_summary_evidence import unknown_answer_abstention


def _row(question_id: str, answer: str, raw: str | None = None) -> dict:
    """构造单题回答；abstained=False 模拟 force_answer 计分."""
    return {
        "question_id": question_id,
        "arms": {
            "a": {
                "answer": answer,
                "answer_raw": answer if raw is None else raw,
                "abstained": False,
            }
        },
    }


def test_unknown_is_counted_even_when_force_answer_disables_abstained_flag() -> None:
    """正常路径：UNKNOWN 与规则门 abstained 分离，P/R 按 miss 标签计算."""
    rows = [
        _row("miss-unknown", "UNKNOWN"),
        _row("hit-unknown", "UNKNOWN"),
        _row("miss-answer", "A"),
    ]
    recall = {"miss-unknown": False, "hit-unknown": True, "miss-answer": False}
    gate = unknown_answer_abstention(rows, "a", recall)
    assert gate["unknown_answer_cases"] == 2
    assert gate["correct_unknown_on_miss"] == 1
    assert gate["false_unknown_on_hit"] == 1
    assert gate["unknown_precision"] == 0.5
    assert gate["unknown_recall_on_miss"] == 0.5
    assert gate["answered_on_miss"] == 1


def test_empty_answer_is_not_counted_as_supported_answer_or_unknown() -> None:
    """边界：空白 raw 既不是 UNKNOWN，也不算作出的实质回答."""
    rows = [_row("miss-empty", "", raw="   "), _row("miss-unknown", "UNKNOWN")]
    recall = {"miss-empty": False, "miss-unknown": False}
    gate = unknown_answer_abstention(rows, "a", recall)
    assert gate["unknown_answer_cases"] == 1
    assert gate["answered_on_miss"] == 0
    assert gate["empty_on_miss"] == 1
    assert gate["answer_rate_on_miss"] == 0.0


def test_missing_recall_labels_are_excluded_not_assumed_miss() -> None:
    """异常边界：无召回标签的题不进入分母或 P/R."""
    gate = unknown_answer_abstention([_row("q", "UNKNOWN")], "a", {})
    assert gate["labeled_cases"] == 0
    assert gate["miss_cases"] == 0
    assert gate["unknown_precision"] is None
