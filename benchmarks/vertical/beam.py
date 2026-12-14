"""BEAM 适配层：把 BEAM 长对话与 probing 问题转成 LongMemEval 形状的评测记录.

BEAM 每个 parquet 行是一段长对话：``chat`` 是若干批次的消息（每批带一个
``time_anchor``），``probing_questions`` 是**字符串化的 dict**，键是 10 个能力类别，
每类若干题，字段含 ``question`` / ``answer``（或 ``ideal_answer`` /
``ideal_response`` / ``ideal_summary``）/ ``rubric`` / ``source_chat_ids``。

转换口径：
- 每个批次作为一个伪会话，会话日期取该批次的 ``time_anchor``；
- ``source_chat_ids``（可能是 list，也可能是 dict of list）里的消息 id 映射回会话，
  得到会话级 gold；映射不到时 ``answer_session_ids`` 为空；
- 参考答案优先取 ``answer`` / ``ideal_answer`` / ``ideal_response`` / ``ideal_summary``；
  四者都为空时退回 ``rubric`` 条目，并在 ``gold_source`` 里标成 ``rubric``，
  这是代理口径，不能当作官方判分。
"""

from __future__ import annotations

import ast
import importlib
import re
from pathlib import Path
from typing import Any

from benchmarks.vertical.errors import VerticalDatasetError, VerticalDependencyError

_MONTHS = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}
_ANCHOR_RE = re.compile(r"([A-Za-z]+)-(\d{1,2})-(\d{4})")
_ANSWER_FIELDS = ("answer", "ideal_answer", "ideal_response", "ideal_summary")


def _parquet() -> Any:
    """按需导入 pyarrow.parquet；缺失时抛评测侧依赖错误."""
    try:
        return importlib.import_module("pyarrow.parquet")
    except ImportError as exc:  # pragma: no cover - 取决于本机环境
        raise VerticalDependencyError("reading BEAM parquet requires pyarrow") from exc


def parse_anchor(value: object) -> str:
    """把 ``March-15-2024`` 转成 ``2024/03/15 00:00``；无法解析返回空串."""
    match = _ANCHOR_RE.search(str(value))
    if not match:
        return ""
    month = _MONTHS.get(match.group(1)[:3].lower())
    if month is None:
        return ""
    return f"{int(match.group(3)):04d}/{month:02d}/{int(match.group(2)):02d} 00:00"


def flatten_ids(source: Any) -> list[int]:
    """把 ``source_chat_ids``（list 或 dict of list）摊平成消息 id 列表."""
    ids: list[int] = []
    if isinstance(source, dict):
        values: list[Any] = [item for value in source.values() for item in _as_list(value)]
    else:
        values = _as_list(source)
    for item in values:
        try:
            ids.append(int(item))
        except (TypeError, ValueError):
            continue
    return ids


def _as_list(value: Any) -> list[Any]:
    """把标量或列表统一成列表."""
    if value is None:
        return []
    return list(value) if isinstance(value, list) else [value]


def parse_probing(value: Any) -> dict[str, list[dict[str, Any]]]:
    """把 ``probing_questions`` 解析成 ``{类别: [题目, ...]}``."""
    payload = value
    if isinstance(value, str):
        try:
            payload = ast.literal_eval(value)
        except (ValueError, SyntaxError) as exc:
            raise VerticalDatasetError("cannot parse probing_questions") from exc
    if not isinstance(payload, dict):
        raise VerticalDatasetError("probing_questions must be a mapping")
    result: dict[str, list[dict[str, Any]]] = {}
    for key, items in payload.items():
        if isinstance(items, list):
            result[str(key)] = [item for item in items if isinstance(item, dict)]
    return result


def gold_text(item: dict[str, Any]) -> tuple[list[str], str]:
    """返回 (参考答案列表, 来源标记)；优先标准答案，否则退回 rubric."""
    golds = [str(item[field]) for field in _ANSWER_FIELDS if item.get(field)]
    if golds:
        return golds, "answer"
    rubric = [str(entry) for entry in _as_list(item.get("rubric")) if str(entry).strip()]
    return rubric, "rubric"


def _sessions(chat: Any, prefix: str, max_messages: int) -> dict[str, Any]:
    """把批次消息转成伪会话，并返回 id→会话 的映射."""
    session_ids: list[str] = []
    dates: list[str] = []
    sessions: list[list[dict[str, str]]] = []
    id_to_session: dict[int, str] = {}
    budget = max_messages if max_messages > 0 else None
    for batch_index, batch in enumerate(chat if isinstance(chat, list) else []):
        messages: list[dict[str, str]] = []
        anchor = ""
        for message in batch if isinstance(batch, list) else []:
            if not isinstance(message, dict):
                continue
            content = str(message.get("content") or "").strip()
            if not content:
                continue
            if not anchor:
                anchor = parse_anchor(message.get("time_anchor"))
            messages.append(
                {"role": str(message.get("role") or "user"), "content": content}
            )
            raw_id = message.get("id")
            if raw_id is None:
                continue
            try:
                id_to_session[int(raw_id)] = f"{prefix}-{batch_index:03d}"
            except (TypeError, ValueError):
                continue
            if budget is not None:
                budget -= 1
                if budget <= 0:
                    break
        if not messages:
            continue
        session_ids.append(f"{prefix}-{batch_index:03d}")
        dates.append(anchor)
        sessions.append(messages)
        if budget is not None and budget <= 0:
            break
    return {
        "haystack_session_ids": session_ids,
        "haystack_dates": dates,
        "haystack_sessions": sessions,
        "id_to_session": id_to_session,
    }


def load_beam(
    path: str | Path,
    *,
    limit: int = 0,
    categories: tuple[str, ...] | None = None,
    max_messages: int = 0,
) -> list[dict[str, Any]]:
    """载入 BEAM parquet 并转成 LongMemEval 形状的记录列表.

    Args:
        path: 某个 split 的 parquet 文件。
        limit: 大于 0 时只取前 ``limit`` 条记录。
        categories: 只保留这些 probing 类别；``None`` 表示全部。
        max_messages: 大于 0 时每段对话最多写入这么多条消息（控制成本）。

    Raises:
        VerticalDatasetError: 结构不符合契约或没有任何可用题目。
        VerticalDependencyError: 本机缺少 pyarrow。
    """
    rows = _parquet().read_table(Path(path)).to_pylist()
    if not rows:
        raise VerticalDatasetError("beam parquet has no rows")
    records: list[dict[str, Any]] = []
    for row_index, row in enumerate(rows):
        conversation_id = str(row.get("conversation_id") or row_index)
        prefix = f"beam-{conversation_id}"
        haystack = _sessions(row.get("chat"), prefix, max_messages)
        if not haystack["haystack_session_ids"]:
            continue
        question_date = next(
            (date for date in reversed(haystack["haystack_dates"]) if date), ""
        )
        probing = parse_probing(row.get("probing_questions"))
        for category, items in probing.items():
            if categories is not None and category not in categories:
                continue
            for index, item in enumerate(items):
                question = str(item.get("question") or "").strip()
                golds, gold_source = gold_text(item)
                if not question or not golds:
                    continue
                session_ids = [
                    haystack["id_to_session"][message_id]
                    for message_id in flatten_ids(item.get("source_chat_ids"))
                    if message_id in haystack["id_to_session"]
                ]
                records.append(
                    {
                        "question_id": f"{prefix}-{category}-{index}",
                        "question_type": f"beam-{category}",
                        "question": question,
                        "question_date": question_date,
                        "answer": golds[0],
                        "answer_session_ids": list(dict.fromkeys(session_ids)),
                        "haystack_session_ids": haystack["haystack_session_ids"],
                        "haystack_dates": haystack["haystack_dates"],
                        "haystack_sessions": haystack["haystack_sessions"],
                        "rubric": [str(entry) for entry in _as_list(item.get("rubric"))],
                        "gold_source": gold_source,
                        "difficulty": item.get("difficulty"),
                        "conversation_id": conversation_id,
                    }
                )
                if limit and len(records) >= limit:
                    return records
    if not records:
        raise VerticalDatasetError("beam produced no records")
    return records
