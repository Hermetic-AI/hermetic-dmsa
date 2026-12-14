"""BEAM 适配层的正常、异常与边界行为."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from benchmarks.vertical.beam import (
    flatten_ids,
    gold_text,
    load_beam,
    parse_anchor,
    parse_probing,
)
from benchmarks.vertical.errors import VerticalDatasetError

pa = pytest.importorskip("pyarrow")
pq = pytest.importorskip("pyarrow.parquet")

PROBING = {
    "information_extraction": [
        {
            "question": "When does my first sprint end?",
            "answer": "My first sprint ends on March 29.",
            "rubric": ["LLM response should state: March 29"],
            "source_chat_ids": [0],
            "difficulty": "easy",
        }
    ],
    "summarization": [
        {
            "question": "Summarize the project progress.",
            "ideal_summary": "Core features first, then deployment.",
            "rubric": ["LLM response should contain: core features"],
            "source_chat_ids": {"first_event": [1], "second_event": [2]},
            "difficulty": "hard",
        }
    ],
    "preference_following": [
        {
            "question": "Which libraries should I use?",
            "rubric": ["LLM response should contain: lightweight libraries"],
            "source_chat_ids": [0],
            "difficulty": "medium",
        }
    ],
}


def _chat() -> list[list[dict[str, Any]]]:
    return [
        [
            {
                "id": 0,
                "index": "1,1",
                "role": "user",
                "content": "My first sprint ends on March 29.",
                "time_anchor": "March-15-2024",
                "question_type": "main_question",
            },
            {"id": 1, "index": "1,2", "role": "assistant", "content": "Noted."},
        ],
        [
            {
                "id": 2,
                "index": "2,1",
                "role": "user",
                "content": "We deploy on March 15.",
                "time_anchor": "April-05-2024",
            }
        ],
    ]


def _write(tmp_path: Path, rows: list[dict[str, Any]]) -> Path:
    path = tmp_path / "100K-00000-of-00001.parquet"
    pq.write_table(pa.Table.from_pylist(rows), path)
    return path


def _row(**overrides: Any) -> dict[str, Any]:
    row: dict[str, Any] = {
        "conversation_id": "1",
        "chat": _chat(),
        "probing_questions": repr(PROBING),
    }
    row.update(overrides)
    return row


def test_parse_anchor_and_flatten_ids() -> None:
    """正常路径：时间锚点转可比较日期，source_chat_ids 的 list/dict 都能摊平."""
    assert parse_anchor("March-15-2024") == "2024/03/15 00:00"
    assert parse_anchor("nope") == ""
    assert flatten_ids([4, "60", "x"]) == [4, 60]
    assert flatten_ids({"first_event": [1], "second_event": [2]}) == [1, 2]
    assert flatten_ids(None) == []


def test_parse_probing_and_gold_text() -> None:
    """正常路径：字符串化 dict 可解析；无标准答案时退回 rubric 并标记来源."""
    parsed = parse_probing(repr(PROBING))
    assert set(parsed) == set(PROBING)
    golds, source = gold_text(parsed["information_extraction"][0])
    assert golds == ["My first sprint ends on March 29."]
    assert source == "answer"
    rubric_golds, rubric_source = gold_text(parsed["preference_following"][0])
    assert rubric_source == "rubric"
    assert rubric_golds == ["LLM response should contain: lightweight libraries"]
    with pytest.raises(VerticalDatasetError):
        parse_probing("not a mapping")


def test_load_beam_builds_records(tmp_path: Path) -> None:
    """正常路径：批次变伪会话、日期来自 time_anchor、source_chat_ids 映射回会话."""
    records = load_beam(_write(tmp_path, [_row()]))
    assert len(records) == 3
    first = records[0]
    assert first["question_type"] == "beam-information_extraction"
    assert first["haystack_session_ids"] == ["beam-1-000", "beam-1-001"]
    assert first["haystack_dates"] == ["2024/03/15 00:00", "2024/04/05 00:00"]
    assert first["question_date"] == "2024/04/05 00:00"
    assert first["answer_session_ids"] == ["beam-1-000"]
    assert first["gold_source"] == "answer"
    assert records[1]["answer_session_ids"] == ["beam-1-000", "beam-1-001"]
    assert records[2]["gold_source"] == "rubric"


def test_load_beam_limit_categories_and_message_cap(tmp_path: Path) -> None:
    """正常路径：limit、类别过滤与消息上限都要生效."""
    path = _write(tmp_path, [_row()])
    assert len(load_beam(path, limit=2)) == 2
    only = load_beam(path, categories=("summarization",))
    assert len(only) == 1
    capped = load_beam(path, max_messages=1)
    assert capped[0]["haystack_session_ids"] == ["beam-1-000"]


def test_load_beam_rejects_bad_input(tmp_path: Path) -> None:
    """异常路径：空表、无 chat、probing 不可解析都必须报错."""
    with pytest.raises(VerticalDatasetError):
        load_beam(_write(tmp_path, []))
    with pytest.raises(VerticalDatasetError):
        load_beam(_write(tmp_path, [_row(chat=[])]))
    with pytest.raises(VerticalDatasetError):
        load_beam(_write(tmp_path, [_row(probing_questions="not a dict")]))
