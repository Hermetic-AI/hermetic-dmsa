"""gold-session oracle 证据的正常、异常与预算边界测试."""

from __future__ import annotations

import pytest

from benchmarks.vertical.oracle_evidence import (
    ORACLE_ARM,
    build_rows,
    oracle_session_evidence,
)


def _record() -> dict:
    """构造两个会话、一个 gold 的最小 LongMemEval 记录。"""
    return {
        "question_id": "q1",
        "question_type": "temporal-reasoning",
        "question": "What happened?",
        "answer": "Delta",
        "answer_session_ids": ["s1"],
        "haystack_session_ids": ["s1", "s2"],
        "haystack_sessions": [
            [
                {"role": "user", "content": "I prefer Delta."},
                {"role": "assistant", "content": "Noted."},
            ],
            [{"role": "user", "content": "unrelated"}],
        ],
    }


def test_oracle_includes_only_gold_session_and_marks_non_deployable() -> None:
    """正常路径：只含 gold 会话，并显式保留 oracle 元数据。"""
    record = _record()
    text = oracle_session_evidence(record, ["s1"])
    assert "s1" in text
    assert "Delta" in text
    assert "unrelated" not in text
    rows = build_rows([record], [{"question_id": "q1"}])
    assert len(rows) == 1
    assert rows[0]["arm"] == ORACLE_ARM
    assert rows[0]["oracle"] is True
    assert rows[0]["deployable"] is False
    assert rows[0]["gold_answer"] == ["Delta"]


def test_oracle_splits_budget_across_multiple_gold_sessions() -> None:
    """边界：多 gold 会话平分总内容预算，单会话上限同时生效。"""
    record = _record()
    record["answer_session_ids"] = ["s1", "s2"]
    text = oracle_session_evidence(record, ["s1", "s2"], max_chars=100, total_content_chars=20)
    assert "session=s1" in text
    assert "session=s2" in text
    assert len(text) < 300
    with pytest.raises(ValueError, match="at least one"):
        oracle_session_evidence(record, [])
    with pytest.raises(ValueError, match="positive"):
        oracle_session_evidence(record, ["s1"], max_chars=0)


def test_oracle_rejects_missing_gold_and_unknown_sample() -> None:
    """异常路径：gold 不在 haystack 或样本缺记录时必须报错。"""
    record = _record()
    with pytest.raises(ValueError, match="absent from haystack"):
        oracle_session_evidence(record, ["missing"])
    with pytest.raises(ValueError, match="absent from dataset"):
        build_rows([record], [{"question_id": "unknown"}])
