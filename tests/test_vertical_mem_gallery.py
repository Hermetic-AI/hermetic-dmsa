"""Mem-Gallery 适配层的正常、异常与边界行为."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from benchmarks.vertical.errors import VerticalDatasetError
from benchmarks.vertical.mem_gallery import (
    load_mem_gallery,
    session_messages,
    to_iso_date,
    turn_messages,
)


def _dialog() -> dict[str, Any]:
    return {
        "character_profile": {"name": "Lena"},
        "multi_session_dialogues": [
            {
                "session_id": "D1",
                "date": "2024-05-12",
                "dialogues": [
                    {
                        "round": "D1:1",
                        "user": "I major in Life Sciences.",
                        "assistant": "Nice.",
                    },
                    {
                        "round": "D1:5",
                        "user": "Look at this dog.",
                        "assistant": "A Maltese.",
                        "input_image": "x.jpg",
                        "image_caption": "a small white dog",
                    },
                ],
            },
            {
                "session_id": "D2",
                "date": "2024-05-23",
                "dialogues": [
                    {"round": "D2:1", "user": "I adopted a dog.", "assistant": "Congrats."}
                ],
            },
        ],
        "human-annotated QAs": [
            {
                "point": "FR",
                "question": "What is Lena majoring in?",
                "answer": "Life Sciences",
                "session_id": ["D1"],
                "clue": ["D1:1"],
            },
            {
                "point": "TTL",
                "question": "What breed is the dog in the image?",
                "answer": "Maltese",
                "session_id": ["D1", "D2"],
                "clue": ["D1:5"],
                "question_image": "../image/QA_IMG_001.jpg",
            },
            {"point": "TR", "question": "", "answer": "2024-05-22", "session_id": ["D2"]},
        ],
    }


def _write(tmp_path: Path, payload: Any, name: str = "dialog.json") -> Path:
    directory = tmp_path / "dialog"
    directory.mkdir(exist_ok=True)
    (directory / name).write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return directory


def test_to_iso_date_and_turn_messages() -> None:
    """正常路径：日期转换；图像轮次降级成 [image] caption 文本."""
    assert to_iso_date("2024-05-12") == "2024/05/12 00:00"
    assert to_iso_date("nope") == ""
    plain = turn_messages({"user": "hi", "assistant": "hello"})
    assert plain == [
        {"role": "user", "content": "hi"},
        {"role": "assistant", "content": "hello"},
    ]
    image = turn_messages(
        {"user": "look", "assistant": "dog", "input_image": "x.jpg", "image_caption": "white dog"}
    )
    assert image[0]["content"] == "look [image] white dog"
    assert turn_messages("not a dict") == []
    assert turn_messages({"user": "  ", "assistant": ""}) == []


def test_session_messages_flattens_turns() -> None:
    """正常路径：一个会话的轮次按 user/assistant 顺序摊平."""
    messages = session_messages(_dialog()["multi_session_dialogues"][0])
    assert [item["role"] for item in messages] == ["user", "assistant", "user", "assistant"]
    assert session_messages({"dialogues": "oops"}) == []


def test_load_mem_gallery_builds_records(tmp_path: Path) -> None:
    """正常路径：跳过带图题目、空题被丢弃、会话级 gold 来自 session_id."""
    records = load_mem_gallery(_write(tmp_path, _dialog()))
    assert len(records) == 1
    record = records[0]
    assert record["question_type"] == "gallery-FR"
    assert record["answer_session_ids"] == ["D1"]
    assert record["haystack_session_ids"] == ["D1", "D2"]
    assert record["haystack_dates"] == ["2024/05/12 00:00", "2024/05/23 00:00"]
    assert record["question_date"] == "2024/05/23 00:00"
    assert record["image_turns_in_context"] == 1
    assert record["clue"] == ["D1:1"]


def test_load_mem_gallery_options(tmp_path: Path) -> None:
    """正常路径：include_image_qa、limit 与 max_files 都要生效."""
    directory = _write(tmp_path, _dialog())
    assert len(load_mem_gallery(directory, include_image_qa=True)) == 2
    assert len(load_mem_gallery(directory, limit=1)) == 1
    assert len(load_mem_gallery(directory, max_files=1)) == 1


def test_load_mem_gallery_rejects_bad_input(tmp_path: Path) -> None:
    """异常路径：空目录、非对象 JSON、无可用题目都必须报错."""
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(VerticalDatasetError):
        load_mem_gallery(empty)
    with pytest.raises(VerticalDatasetError):
        load_mem_gallery(_write(tmp_path, ["not an object"]))
    with pytest.raises(VerticalDatasetError):
        load_mem_gallery(_write(tmp_path, {"multi_session_dialogues": []}))
