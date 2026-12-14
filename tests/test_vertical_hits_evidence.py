"""检索命中转冻结证据的正常、异常与边界测试."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from benchmarks.vertical.hits_evidence import (
    convert_rows,
    evidence_text,
    load_dump,
    write_jsonl,
)


def _record(question_id: str = "q1") -> dict:
    """构造最小数据集记录."""
    return {
        "question_id": question_id,
        "question": "Where did I stay?",
        "answer": ["Hotel Miami"],
        "answer_session_ids": ["s1"],
    }


def _dump_row(question_id: str = "q1", arm: str = "hybrid") -> dict:
    """构造一条带命中正文的转储."""
    return {
        "question_id": question_id,
        "question_type": "single-session-user",
        "arm": arm,
        "ranked": ["s1"],
        "hits": [
            {"score": 1.0, "content": "I stayed at Hotel Miami."},
            {"score": 0.5, "content": "x" * 30},
        ],
    }


def test_evidence_text_matches_numbering_and_truncation() -> None:
    """正常路径：证据编号连续，单条按字符预算截断."""
    text = evidence_text(_dump_row()["hits"], max_chars=10)
    assert text.startswith("[evidence 1]\nI stayed ")
    assert "[evidence 2]\nxxxxxxxxxx" in text
    assert "x" * 11 not in text


def test_convert_rows_maps_arm_and_gold() -> None:
    """正常路径：hybrid 映射为 hybrid_evidence，并补回 gold 答案."""
    rows = convert_rows([_dump_row(), _dump_row("q2", "sparse")], [_record()])
    assert len(rows) == 1
    row = rows[0]
    assert row["arm"] == "hybrid_evidence"
    assert row["gold_answer"] == ["Hotel Miami"]
    assert row["question"] == "Where did I stay?"
    assert row["ranked_sessions"] == ["s1"]


def test_convert_rows_rejects_unknown_question() -> None:
    """异常路径：转储题目不在数据集时必须报错，不能静默丢 gold."""
    with pytest.raises(ValueError, match="not found in dataset"):
        convert_rows([_dump_row("missing")], [_record()])


def test_convert_rows_rejects_non_list_hits() -> None:
    """异常路径：hits 结构损坏时明确报错."""
    row = _dump_row()
    row["hits"] = None
    with pytest.raises(ValueError, match="hits must be a list"):
        convert_rows([row], [_record()])


def test_load_dump_validates_required_fields(tmp_path: Path) -> None:
    """异常路径：缺字段的 JSONL 行必须带行号报错."""
    path = tmp_path / "hits.jsonl"
    path.write_text(json.dumps({"question_id": "q1"}) + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="line 1 missing fields"):
        load_dump(path)


def test_write_jsonl_roundtrip(tmp_path: Path) -> None:
    """正常路径：写出的每行都是独立可解析的 JSON."""
    path = tmp_path / "evidence.jsonl"
    write_jsonl([{"question_id": "q1", "arm": "hybrid_evidence"}], path)
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    assert rows == [{"question_id": "q1", "arm": "hybrid_evidence"}]


def test_load_dump_skips_blank_lines(tmp_path: Path) -> None:
    """边界：空行跳过，有效行正常返回."""
    path = tmp_path / "hits.jsonl"
    path.write_text("\n" + json.dumps(_dump_row()) + "\n\n", encoding="utf-8")
    assert len(load_dump(path)) == 1
