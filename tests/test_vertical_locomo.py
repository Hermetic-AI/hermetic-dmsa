"""LoCoMo 适配层的正常、异常与边界行为."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from benchmarks.vertical.errors import VerticalDatasetError
from benchmarks.vertical.locomo import (
    evidence_sessions,
    load_locomo,
    session_index,
    session_keys,
    session_turns,
    to_iso_date,
)


def _sample() -> dict[str, Any]:
    return {
        "sample_id": "conv-1",
        "conversation": {
            "speaker_a": "Caroline",
            "speaker_b": "Melanie",
            "session_1_date_time": "1:56 pm on 8 May, 2023",
            "session_1": [
                {"speaker": "Caroline", "dia_id": "D1:1", "text": "I went to a support group."},
                {"speaker": "Melanie", "dia_id": "D1:2", "text": ""},
            ],
            "session_2_date_time": "10:00 am on 9 May, 2023",
            "session_2": [
                {"speaker": "Melanie", "dia_id": "D2:1", "text": "I painted a sunrise."}
            ],
            "session_3_date_time": "3:00 pm on 10 May, 2023",
        },
        "qa": [
            {
                "question": "When did Caroline go?",
                "answer": "7 May 2023",
                "evidence": ["D1:1"],
                "category": 2,
            },
            {
                "question": "What is Caroline's identity?",
                "answer": "Transgender woman",
                "evidence": ["D1:1", "D2:1"],
                "category": 1,
            },
            {
                "question": "Where does Caroline live?",
                "answer": "Not mentioned in the conversation",
                "adversarial_answer": "Paris",
                "evidence": [],
                "category": 5,
            },
        ],
    }


def _write(tmp_path: Path, payload: Any) -> Path:
    path = tmp_path / "locomo.json"
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return path


def test_to_iso_date_parses_locomo_format() -> None:
    """正常路径：12 小时制与月份名要转成可比较的 24 小时制日期串."""
    assert to_iso_date("1:56 pm on 8 May, 2023") == "2023/05/08 13:56"
    assert to_iso_date("12:05 am on 1 Jan, 2024") == "2024/01/01 00:05"
    assert to_iso_date("no date here") == ""


def test_session_keys_sorted_numerically() -> None:
    """正常路径：会话键按数字序而不是字典序排序，且只保留有轮次的会话."""
    keys = session_keys(_sample()["conversation"])
    assert keys == ["session_1", "session_2"]
    assert session_index("session_12") == 12
    assert session_index("nope") == 0


def test_session_turns_skips_empty_text() -> None:
    """边界：空正文轮次必须被丢弃，非 dict 元素不能抛异常."""
    turns = session_turns(_sample()["conversation"]["session_1"])
    assert turns == [{"role": "Caroline", "content": "I went to a support group."}]
    assert session_turns("not a list") == []


def test_evidence_sessions_dedupes_and_ignores_garbage() -> None:
    """正常路径：证据还原成会话键、去重保序，无法解析的条目被忽略."""
    assert evidence_sessions(["D1:3", "D2:8", "D1:9", "junk"]) == ["session_1", "session_2"]
    assert evidence_sessions(None) == []


def test_load_locomo_builds_longmemeval_records(tmp_path: Path) -> None:
    """正常路径：记录字段齐全，日期对齐，question_date 取最后有轮次的会话."""
    records = load_locomo(_write(tmp_path, [_sample()]))
    assert len(records) == 3
    first = records[0]
    assert first["question_id"] == "conv-1-0"
    assert first["question_type"] == "locomo-cat2"
    assert first["answer_session_ids"] == ["session_1"]
    assert first["haystack_session_ids"] == ["session_1", "session_2"]
    assert first["haystack_dates"] == ["2023/05/08 13:56", "2023/05/09 10:00"]
    assert first["question_date"] == "2023/05/09 10:00"
    assert first["haystack_sessions"][0][0]["role"] == "Caroline"
    assert records[2]["answer_session_ids"] == []
    assert records[2]["adversarial_answer"] == "Paris"


def test_load_locomo_filters_categories_and_limit(tmp_path: Path) -> None:
    """正常路径：category 过滤与 limit 都要生效."""
    path = _write(tmp_path, [_sample()])
    assert len(load_locomo(path, categories=(5,))) == 1
    assert len(load_locomo(path, limit=2)) == 2
    assert len(load_locomo(path, categories=(1, 2))) == 2


def test_load_locomo_rejects_bad_payload(tmp_path: Path) -> None:
    """异常路径：空列表、缺字段与全空会话都必须抛 VerticalDatasetError."""
    with pytest.raises(VerticalDatasetError):
        load_locomo(_write(tmp_path, []))
    with pytest.raises(VerticalDatasetError):
        load_locomo(_write(tmp_path, [{"sample_id": "x"}]))
    broken = _sample()
    broken["conversation"]["session_1"] = []
    broken["conversation"]["session_2"] = []
    with pytest.raises(VerticalDatasetError):
        load_locomo(_write(tmp_path, [broken]))


def test_load_locomo_rejects_no_matching_category(tmp_path: Path) -> None:
    """边界：过滤后没有任何题目时不能返回空列表."""
    with pytest.raises(VerticalDatasetError):
        load_locomo(_write(tmp_path, [_sample()]), categories=(9,))
