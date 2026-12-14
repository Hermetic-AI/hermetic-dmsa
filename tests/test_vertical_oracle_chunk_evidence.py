"""gold-session chunk 过滤的正常、空命中与异常输入测试."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from benchmarks.vertical.oracle_chunk_evidence import (
    ORACLE_CHUNK_ARM,
    build_row,
    filtered_gold_hits,
)


def _hits() -> list[SimpleNamespace]:
    """构造 gold/非 gold 与排序不同的假 hits。"""
    return [
        SimpleNamespace(id="c1", content="gold one"),
        SimpleNamespace(id="c2", content="other"),
        SimpleNamespace(id="c3", content="gold two"),
    ]


def test_filtered_gold_hits_keeps_rank_and_limit() -> None:
    """正常路径：只保留 gold 会话 chunk，保持原检索顺序并限量。"""
    mapping = {"c1": "s1", "c2": "s2", "c3": "s1"}
    selected = filtered_gold_hits(_hits(), mapping, {"s1"}, limit=1)
    assert [hit.id for hit in selected] == ["c1"]
    selected = filtered_gold_hits(_hits(), mapping, {"s1"}, limit=5)
    assert [hit.id for hit in selected] == ["c1", "c3"]
    assert filtered_gold_hits(_hits(), mapping, {"missing"}) == []


def test_build_row_marks_oracle_and_preserves_gold_answer() -> None:
    """正常路径：证据行带不可部署标记、候选数和 gold 答案。"""
    record = {
        "question_id": "q1",
        "question_type": "t",
        "question": "q",
        "answer": ["Delta"],
        "answer_session_ids": ["s1"],
    }
    row = build_row(
        record,
        _hits(),
        {"c1": "s1", "c2": "s2", "c3": "s1"},
        max_chars=1200,
        candidate_k=50,
    )
    assert row["arm"] == ORACLE_CHUNK_ARM
    assert row["oracle"] is True
    assert row["deployable"] is False
    assert row["gold_answer"] == ["Delta"]
    assert row["gold_chits"] == 2
    assert "gold one" in row["evidence"]
    assert "other" not in row["evidence"]


def test_generate_rejects_unknown_sample_ids() -> None:
    """异常路径：样本 ID 不在数据集时不能静默少跑。"""
    from benchmarks.vertical.oracle_chunk_evidence import generate

    with pytest.raises(ValueError, match="absent from dataset"):
        generate([], {"missing"})
