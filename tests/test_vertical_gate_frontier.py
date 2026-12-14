"""top-1 分数门前沿的正常、异常与边界测试."""

from __future__ import annotations

import pytest

from benchmarks.vertical.errors import VerticalEvalError
from benchmarks.vertical.gate_frontier import build_frontier


def _qa(question_id: str, *, correct: bool, recall: bool | None = None) -> dict:
    """构造单行答案；recall 默认不写，以验证 dump 连接."""
    answer = {"substring": correct, "abstained": False}
    if recall is not None:
        answer["evidence_recall"] = recall
    return {"question_id": question_id, "arms": {"a": answer}}


def _dump(
    question_id: str, score: float, *, recall: bool, gold: list[str] | None = None
) -> dict:
    """构造一条 hits 转储，ranked 与 gold 决定命中标签."""
    gold_ids = gold if gold is not None else (["g1"] if recall else ["missing"])
    return {
        "question_id": question_id,
        "hits": [{"score": score}],
        "ranked": ["g1"] if recall else ["other"],
        "gold_session_ids": gold_ids,
    }


def test_frontier_finds_zero_wrong_cost_and_oracle_upper_bound() -> None:
    """正常路径：逐阈值记录代价，oracle 与真实分数门明确区分."""
    qa_rows = [
        _qa("hit-right", correct=True, recall=True),
        _qa("miss-wrong", correct=False, recall=False),
        _qa("miss-lucky", correct=True, recall=False),
    ]
    dump_rows = [
        _dump("hit-right", 0.9, recall=True),
        _dump("miss-wrong", 0.1, recall=False),
        _dump("miss-lucky", 0.8, recall=False),
    ]
    report = build_frontier(qa_rows, dump_rows, source_arm="a")
    assert report["cases"] == 3
    assert report["baseline"]["wrong_on_miss"] == 1
    zero = report["first_zero_wrong_on_miss"]
    assert zero["answered_on_miss"] == 1
    assert zero["wrong_on_miss"] == 0
    assert zero["abstain_cases"] == 1
    assert zero["correct_answer_on_miss_lost"] == 0
    all_miss = report["oracle_all_miss_NOT_DEPLOYABLE"]
    assert all_miss["blocked_cases"] == 2
    assert all_miss["end_to_end_accuracy"] == pytest.approx(1 / 3, abs=0.0001)
    wrong_only = report["oracle_wrong_on_miss_only_NOT_DEPLOYABLE"]
    assert wrong_only["blocked_cases"] == 1
    assert wrong_only["end_to_end_accuracy"] == pytest.approx(2 / 3, abs=0.0001)
    assert wrong_only["deployable"] is False
    assert report["official_score"] is None


def test_frontier_zero_answer_requires_blocking_lucky_guess() -> None:
    """边界：只消除错误不等于零作答；蒙对的未命中样本也会被拦."""
    qa_rows = [_qa("lucky", correct=True, recall=False)]
    dump_rows = [_dump("lucky", 0.2, recall=False)]
    report = build_frontier(qa_rows, dump_rows, source_arm="a")
    assert report["first_zero_wrong_on_miss"]["answered_on_miss"] == 1
    assert report["first_zero_answer_on_miss"]["answered_on_miss"] == 0
    assert report["first_zero_answer_on_miss"]["correct_answer_on_miss_lost"] == 1


def test_frontier_rejects_missing_or_mismatched_recall_labels() -> None:
    """异常路径：缺 hits 或 QA/dump 召回不一致时不能静默出指标."""
    with pytest.raises(VerticalEvalError, match="missing answer or retrieval dump"):
        build_frontier([_qa("q", correct=False)], [], source_arm="a")
    with pytest.raises(VerticalEvalError, match="evidence_recall mismatch"):
        build_frontier(
            [_qa("q", correct=False, recall=True)],
            [_dump("q", 0.1, recall=False)],
            source_arm="a",
        )
    with pytest.raises(VerticalEvalError, match="non-empty"):
        build_frontier([], [], source_arm="a")
