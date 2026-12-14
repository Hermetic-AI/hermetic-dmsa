"""PersonaMem-v1 适配层：把偏好演化 MCQ 转成 LongMemEval 形状的评测记录.

PersonaMem 的结构：``questions_*.csv`` 每行一题（四选一），通过
``shared_context_id`` 指向 ``shared_contexts_*.jsonl`` 里的一段长对话，
``end_index_in_shared_context`` 给出该题应当看到的消息条数（截断点）。

转换口径：
- haystack = 该题的共享上下文按 ``end_index`` 截断后的消息，按 ``session_size``
  条一组切成伪会话，写入 DMSA 后走同一套检索；
- 数据集**没有会话级证据标注**，因此 ``answer_session_ids`` 为空，
  证据召回在汇总时按"无 gold"处理，不计为 0；
- 判分主口径是选项字母精确匹配（``mcq_answer`` + ``options``），
  不是 LLM judge。
"""

from __future__ import annotations

import ast
import csv
import json
from pathlib import Path
from typing import Any

from benchmarks.vertical.errors import VerticalDatasetError

REQUIRED_COLUMNS = (
    "question_id",
    "question_type",
    "user_question_or_message",
    "correct_answer",
    "all_options",
    "shared_context_id",
)


def parse_options(raw: object) -> list[str]:
    """解析 ``all_options`` 字段（Python 字面量列表或 JSON 数组）."""
    text = str(raw).strip()
    if not text:
        return []
    for parser in (ast.literal_eval, json.loads):
        try:
            parsed = parser(text)
        except (ValueError, SyntaxError):
            continue
        if isinstance(parsed, list):
            return [str(item) for item in parsed]
    raise VerticalDatasetError("cannot parse all_options field")


def option_letter(option: str) -> str:
    """从 ``"(c) text"`` 取出 ``c``；取不到时返回空串."""
    text = str(option).strip()
    if text.startswith("(") and ")" in text:
        return text[1 : text.index(")")].strip().lower()
    return ""


def load_contexts(path: str | Path) -> dict[str, list[dict[str, str]]]:
    """读入 ``shared_contexts_*.jsonl``，返回 ``{context_id: messages}``."""
    contexts: dict[str, list[dict[str, str]]] = {}
    with Path(path).open("r", encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            payload = json.loads(line)
            if not isinstance(payload, dict):
                raise VerticalDatasetError("shared context line must be an object")
            for key, messages in payload.items():
                if not isinstance(messages, list):
                    raise VerticalDatasetError("shared context messages must be a list")
                contexts[str(key)] = [
                    {
                        "role": str(item.get("role") or "user"),
                        "content": str(item.get("content") or ""),
                    }
                    for item in messages
                    if isinstance(item, dict)
                ]
    if not contexts:
        raise VerticalDatasetError("no shared contexts found")
    return contexts


def _group(messages: list[dict[str, str]], prefix: str, size: int) -> dict[str, Any]:
    """把消息序列按固定条数切成伪会话."""
    session_ids: list[str] = []
    sessions: list[list[dict[str, str]]] = []
    for start in range(0, len(messages), size):
        block = [item for item in messages[start : start + size] if item["content"].strip()]
        if not block:
            continue
        session_ids.append(f"{prefix}-{len(session_ids):04d}")
        sessions.append(block)
    return {
        "haystack_session_ids": session_ids,
        "haystack_dates": ["" for _ in session_ids],
        "haystack_sessions": sessions,
    }


def load_personamem(
    questions_path: str | Path,
    contexts_path: str | Path,
    *,
    limit: int = 0,
    session_size: int = 10,
) -> list[dict[str, Any]]:
    """载入 PersonaMem-v1 并转成 LongMemEval 形状的记录列表.

    Args:
        questions_path: ``questions_32k.csv`` 等。
        contexts_path: 对应的 ``shared_contexts_32k.jsonl``。
        limit: 大于 0 时只取前 ``limit`` 条记录。
        session_size: 每个伪会话的消息条数。

    Raises:
        VerticalDatasetError: 列缺失、上下文缺失或没有任何可用题目。
    """
    if session_size <= 0:
        raise VerticalDatasetError("session_size must be positive")
    contexts = load_contexts(contexts_path)
    with Path(questions_path).open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        fieldnames = reader.fieldnames or []
        missing = [column for column in REQUIRED_COLUMNS if column not in fieldnames]
        if missing:
            raise VerticalDatasetError(f"questions csv missing columns: {missing}")
        rows = list(reader)
    records: list[dict[str, Any]] = []
    for row in rows:
        context_id = str(row["shared_context_id"]).strip()
        messages = contexts.get(context_id)
        if messages is None:
            continue
        raw_end = str(row.get("end_index_in_shared_context") or "").strip()
        end = int(raw_end) if raw_end.isdigit() else len(messages)
        visible = messages[: max(0, min(end, len(messages)))]
        options = parse_options(row["all_options"])
        gold_letter = option_letter(str(row["correct_answer"]))
        gold_text = next(
            (item for item in options if option_letter(item) == gold_letter),
            str(row["correct_answer"]),
        )
        record: dict[str, Any] = {
            "question_id": str(row["question_id"]),
            "question_type": str(row["question_type"]),
            "question": str(row["user_question_or_message"]),
            "question_date": "",
            "answer": gold_text,
            "answer_session_ids": [],
            "options": options,
            "mcq_answer": gold_letter,
            "persona_id": str(row.get("persona_id") or ""),
            "topic": str(row.get("topic") or ""),
            **_group(visible, f"pm-{context_id[:8]}", session_size),
        }
        if not record["haystack_session_ids"]:
            continue
        records.append(record)
        if limit and len(records) >= limit:
            break
    if not records:
        raise VerticalDatasetError("personamem produced no records")
    return records
