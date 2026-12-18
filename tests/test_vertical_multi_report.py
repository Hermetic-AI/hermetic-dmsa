"""多数据集汇总与 Markdown 渲染的正常、异常与边界行为."""

from __future__ import annotations

from typing import Any

from benchmarks.vertical.multi_report import aggregate, markdown, summarize


def _item(**overrides: Any) -> dict[str, Any]:
    item: dict[str, Any] = {
        "answer": "工商管理",
        "answer_raw": "工商管理",
        "abstained": False,
        "coverage": None,
        "seconds": 1.0,
        "prompt_tokens": 100,
        "eval_tokens": 5,
        "evidence_chars": 200,
        "evidence_recall": True,
        "substring": True,
        "f1": 1.0,
    }
    item.update(overrides)
    return item


def _row(question_type: str, **overrides: Any) -> dict[str, Any]:
    return {
        "question_id": "q",
        "question_type": question_type,
        "question": "问题",
        "gold_answer": ["工商管理"],
        "arms": {"sparse_evidence": _item(**overrides)},
    }


def test_summarize_basic_rates() -> None:
    """正常路径：作答率、准确率与平均耗时都要算对."""
    rows = [
        _row("t1"),
        _row("t1", substring=False, f1=0.0),
        _row("t1", abstained=True, substring=False, f1=0.0),
    ]
    summary = summarize(rows, "sparse_evidence")
    assert summary["task_count"] == 3
    assert summary["answered_rate"] == 0.6667
    assert summary["abstain_rate"] == 0.3333
    assert summary["answer_accuracy"] == 0.5
    assert summary["end_to_end_accuracy"] == 0.3333
    assert summary["evidence_recall"] == 1.0


def test_summarize_ignores_missing_session_gold() -> None:
    """边界：evidence_recall 为 None 的题不计入召回分母."""
    rows = [_row("t1"), _row("t1", evidence_recall=None)]
    summary = summarize(rows, "sparse_evidence")
    assert summary["evidence_recall"] == 1.0
    assert summary["evidence_recall_tasks"] == 1


def test_summarize_judge_and_mcq_blocks() -> None:
    """正常路径：judge 只在已判定的题上算准确率，选择题单独给 mcq 准确率."""
    rows = [
        _row("t1", judge={"verdict": "CORRECT", "raw": "", "verified": False}),
        _row("t1", judge={"verdict": "UNPARSED", "raw": "?", "verified": False}),
        _row("t1", mcq={"predicted": "c", "gold": "c", "correct": True}),
        _row("t1", mcq={"predicted": "", "gold": "c", "correct": False}),
    ]
    summary = summarize(rows, "sparse_evidence")
    assert summary["judge_accuracy_unverified"] == 1.0
    assert summary["judge_graded_tasks"] == 1
    assert summary["judge_verdicts_unverified"] == {"CORRECT": 1, "UNPARSED": 1}
    assert summary["mcq_accuracy"] == 0.5
    assert summary["mcq_parsed_rate"] == 0.5


def test_summarize_missing_arm_returns_empty() -> None:
    """边界：臂不存在时只返回 task_count 0 与 skipped_count 0，不抛异常."""
    assert summarize([_row("t1")], "no_memory") == {"task_count": 0, "skipped_count": 0}


def test_aggregate_splits_by_question_type() -> None:
    """正常路径：整体与按题型分层都要给全."""
    rows = [_row("t1"), _row("t2", substring=False)]
    metrics = aggregate(rows, ("sparse_evidence",))
    assert set(metrics["overall"]) == {"sparse_evidence"}
    assert set(metrics["by_question_type"]) == {"t1", "t2"}
    assert metrics["by_question_type"]["t2"]["sparse_evidence"]["answer_accuracy"] == 0.0


def test_markdown_renders_null_metrics_as_dash() -> None:
    """边界：None 指标渲染成 —，并保留 official_score 为 null 的声明."""
    report = {
        "run_metadata": {
            "kind": "personamem",
            "model": "fake",
            "record_count": 1,
            "error_count": 0,
            "judge_enabled": False,
            "cjk_scoring": False,
            "dataset": "x.csv",
        },
        "official_score": None,
        "metrics": aggregate([_row("t1", evidence_recall=None)], ("sparse_evidence",)),
    }
    text = markdown(report)
    assert "official_score" in text
    assert "| personamem |" not in text
    assert "—" in text
    assert text.endswith("\n")
