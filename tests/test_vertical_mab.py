"""MemoryAgentBench 适配层的正常、异常与边界行为."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from benchmarks.vertical.errors import VerticalDatasetError
from benchmarks.vertical.mab import load_mab, split_context

pa = pytest.importorskip("pyarrow")
pq = pytest.importorskip("pyarrow.parquet")


def _write(tmp_path: Path, rows: list[dict[str, Any]], name: str = "Conflict_Resolution") -> Path:
    path = tmp_path / f"{name}-00000-of-00001.parquet"
    if rows:
        table = pa.Table.from_pylist(rows)
    else:
        table = pa.table({"context": [], "questions": [], "answers": [], "metadata": []})
    pq.write_table(table, path)
    return path


def _row(context: str, questions: list[str], answers: list[Any]) -> dict[str, Any]:
    return {
        "context": context,
        "questions": questions,
        "answers": answers,
        "metadata": {
            "question_ids": [f"q{index}" for index in range(len(questions))],
            "question_types": ["fact"] * len(questions),
        },
    }


def test_split_context_uses_markers() -> None:
    """正常路径：有 Document/Dialogue 标记时按标记切块."""
    text = "Document 1:\nalpha\nDocument 2:\nbeta\nDocument 3:\ngamma"
    assert split_context(text) == ["Document 1:\nalpha", "Document 2:\nbeta", "Document 3:\ngamma"]


def test_split_context_falls_back_to_fixed_blocks() -> None:
    """边界：无标记时按字符预算切块，空文本返回空列表."""
    assert split_context("abcdefghij", block_chars=4) == ["abcd", "efgh", "ij"]
    assert split_context("   ") == []


def test_load_mab_builds_records(tmp_path: Path) -> None:
    """正常路径：每题一条记录，伪会话与 gold 列表对齐."""
    path = _write(
        tmp_path,
        [_row("Document 1:\nalpha\nDocument 2:\nbeta", ["Q1", "Q2"], [["A1"], ["A2", "A2b"]])],
    )
    records = load_mab(path)
    assert len(records) == 2
    first = records[0]
    assert first["question_id"] == "q0"
    assert first["question_type"] == "fact"
    assert first["answer"] == "A1"
    assert first["answer_session_ids"] == []
    assert first["haystack_session_ids"] == ["mab-0-00000", "mab-0-00001"]
    assert first["haystack_sessions"][0][0]["content"].startswith("Document 1:")
    assert records[1]["answer"] == "A2"


def test_load_mab_limit_and_truncation(tmp_path: Path) -> None:
    """正常路径：limit 与 max_context_chars 都要生效."""
    path = _write(
        tmp_path,
        [_row("Document 1:\nalpha\nDocument 2:\nbeta", ["Q1", "Q2", "Q3"], [["A"], ["B"], ["C"]])],
    )
    assert len(load_mab(path, limit=2)) == 2
    truncated = load_mab(path, max_context_chars=20)
    assert len(truncated[0]["haystack_session_ids"]) == 1


def test_load_mab_skips_unusable_questions(tmp_path: Path) -> None:
    """边界：空问题与无 gold 的题目被跳过."""
    path = _write(
        tmp_path,
        [_row("Document 1:\nalpha\nDocument 2:\nbeta", ["", "Q2"], [[], ["B"]])],
    )
    records = load_mab(path)
    assert len(records) == 1
    assert records[0]["question"] == "Q2"


def test_load_mab_rejects_bad_input(tmp_path: Path) -> None:
    """异常路径：空表、非正 block_chars、空白上下文都必须报错."""
    empty = _write(tmp_path, [])
    with pytest.raises(VerticalDatasetError):
        load_mab(empty)
    path = _write(tmp_path, [_row("Document 1:\nalpha\nDocument 2:\nbeta", ["Q"], [["A"]])])
    with pytest.raises(VerticalDatasetError):
        load_mab(path, block_chars=0)
    blank = _write(tmp_path, [_row("   ", ["Q"], [["A"]])], name="Blank")
    with pytest.raises(VerticalDatasetError):
        load_mab(blank)
