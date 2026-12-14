"""PersonaMem-v1 适配层的正常、异常与边界行为."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

import pytest

from benchmarks.vertical.errors import VerticalDatasetError
from benchmarks.vertical.personamem import (
    load_contexts,
    load_personamem,
    option_letter,
    parse_options,
)

CONTEXT_ID = "ctx-1"
OPTIONS = [
    "(a) You dislike music production, so this must have been interesting.",
    "(b) Anyone who loves eclectic sounds would enjoy it.",
    "(c) You enjoy blending Pacific sounds with modern beats.",
    "(d) You should avoid music events entirely.",
]
QUESTIONS = [
    "I attended an event with modern beats and Pacific sounds.",
    "What should I do this weekend?",
]


def _write_contexts(tmp_path: Path, messages: list[dict[str, str]]) -> Path:
    path = tmp_path / "shared_contexts.jsonl"
    path.write_text(
        json.dumps({CONTEXT_ID: messages}, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return path


def _write_questions(tmp_path: Path, rows: list[dict[str, Any]]) -> Path:
    path = tmp_path / "questions.csv"
    fieldnames = [
        "persona_id",
        "question_id",
        "question_type",
        "topic",
        "user_question_or_message",
        "correct_answer",
        "all_options",
        "shared_context_id",
        "end_index_in_shared_context",
    ]
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow(row)
    return path


def _messages(count: int) -> list[dict[str, str]]:
    return [
        {"role": "user" if index % 2 == 0 else "assistant", "content": f"message {index}"}
        for index in range(count)
    ]


def _row(question_id: str, question: str, end: str) -> dict[str, Any]:
    return {
        "persona_id": "0",
        "question_id": question_id,
        "question_type": "recall_user_shared_facts",
        "topic": "musicRecommendation",
        "user_question_or_message": question,
        "correct_answer": "(c)",
        "all_options": repr(OPTIONS),
        "shared_context_id": CONTEXT_ID,
        "end_index_in_shared_context": end,
    }


def test_option_letter_and_parse_options() -> None:
    """正常路径：选项字母抽取与 Python 字面量列表解析."""
    assert option_letter("(c) text") == "c"
    assert option_letter("no letter") == ""
    assert parse_options(repr(OPTIONS)) == OPTIONS
    assert parse_options(json.dumps(OPTIONS)) == OPTIONS
    assert parse_options("") == []


def test_parse_options_rejects_garbage() -> None:
    """异常路径：无法解析的选项字段必须抛 VerticalDatasetError."""
    with pytest.raises(VerticalDatasetError):
        parse_options("not a list at all")


def test_load_contexts_reads_messages(tmp_path: Path) -> None:
    """正常路径：上下文按 id 索引，缺 role/content 时有安全默认值."""
    path = _write_contexts(tmp_path, [{"role": "system", "content": "persona"}, {"content": "hi"}])
    contexts = load_contexts(path)
    assert contexts[CONTEXT_ID][0] == {"role": "system", "content": "persona"}
    assert contexts[CONTEXT_ID][1] == {"role": "user", "content": "hi"}


def test_load_contexts_rejects_empty(tmp_path: Path) -> None:
    """异常路径：没有任何上下文行时必须报错."""
    path = tmp_path / "empty.jsonl"
    path.write_text("", encoding="utf-8")
    with pytest.raises(VerticalDatasetError):
        load_contexts(path)


def test_load_personamem_builds_records(tmp_path: Path) -> None:
    """正常路径：按 end_index 截断、切成伪会话，并带 MCQ 选项与 gold 字母."""
    questions = _write_questions(
        tmp_path, [_row("q1", QUESTIONS[0], "4"), _row("q2", QUESTIONS[1], "")]
    )
    contexts = _write_contexts(tmp_path, _messages(12))
    records = load_personamem(questions, contexts, session_size=2)
    assert len(records) == 2
    first = records[0]
    assert first["question_id"] == "q1"
    assert first["mcq_answer"] == "c"
    assert first["options"] == OPTIONS
    assert first["answer"] == OPTIONS[2]
    assert first["answer_session_ids"] == []
    assert first["haystack_session_ids"] == ["pm-ctx-1-0000", "pm-ctx-1-0001"]
    assert first["haystack_sessions"][0][0]["content"] == "message 0"
    assert len(records[1]["haystack_session_ids"]) == 6


def test_load_personamem_limit_and_missing_context(tmp_path: Path) -> None:
    """边界：limit 生效；上下文 id 不存在的题目被跳过."""
    questions = _write_questions(
        tmp_path,
        [
            _row("q1", QUESTIONS[0], "4"),
            {**_row("q2", QUESTIONS[1], "4"), "shared_context_id": "missing"},
        ],
    )
    contexts = _write_contexts(tmp_path, _messages(6))
    assert len(load_personamem(questions, contexts, session_size=2)) == 1
    assert len(load_personamem(questions, contexts, session_size=2, limit=1)) == 1


def test_load_personamem_rejects_bad_input(tmp_path: Path) -> None:
    """异常路径：缺列、非正 session_size、无可用题目都必须报错."""
    contexts = _write_contexts(tmp_path, _messages(4))
    questions = _write_questions(tmp_path, [_row("q1", QUESTIONS[0], "4")])
    with pytest.raises(VerticalDatasetError):
        load_personamem(questions, contexts, session_size=0)
    bad = tmp_path / "bad.csv"
    bad.write_text("question_id,question_type\nq1,t\n", encoding="utf-8")
    with pytest.raises(VerticalDatasetError):
        load_personamem(bad, contexts)
    empty = _write_questions(tmp_path, [{**_row("q1", QUESTIONS[0], "0")}])
    with pytest.raises(VerticalDatasetError):
        load_personamem(empty, contexts, session_size=2)
