"""LongMemEval 会话写入适配：日期/序号标签与 admission 审计.

只改评测侧写入文本，不改变 DMSA 检索策略默认值。序号按非空会话实际进入
写入循环的顺序递增，用于验证"写入先后"是否提供日期之外的时间坐标。
"""

from __future__ import annotations

import re
from collections import Counter
from typing import Any

from dmsa.memory import CodingMemory, SourceMessage

_DATE = re.compile(r"(\d{4})/(\d{2})/(\d{2})(?:.*?(\d{2}):(\d{2}))?")


def parse_day(value: object) -> tuple[int, int, int, int, int] | None:
    """把 LongMemEval 的日期串解析成可比较的元组."""
    match = _DATE.search(str(value))
    if not match:
        return None
    year, month, day, hour, minute = match.groups()
    return (int(year), int(month), int(day), int(hour or 0), int(minute or 0))


def date_tag(value: object) -> str:
    """把数据集日期串转成写进消息正文的时间坐标标签."""
    day = parse_day(value)
    if not day:
        return "[date unknown]"
    year, month, date, hour, minute = day
    return f"[{year:04d}-{month:02d}-{date:02d} {hour:02d}:{minute:02d}]"


def session_messages(session: Any) -> list[SourceMessage]:
    """把一个会话的轮次转成 SourceMessage，跳过空内容."""
    messages: list[SourceMessage] = []
    for turn in session if isinstance(session, list) else []:
        if not isinstance(turn, dict):
            continue
        content = turn.get("content")
        role = str(turn.get("role") or "user")
        if not isinstance(content, str) or not content.strip():
            continue
        messages.append(SourceMessage(role, content))
    return messages


def ingest_record(
    memory: CodingMemory,
    scope: str,
    record: dict[str, Any],
    *,
    chronological: bool,
    date_prefix: bool = False,
    sequence_prefix: bool = False,
) -> dict[str, Any]:
    """按（可选）时间顺序写入全部 haystack 会话，并记录写入门控判定.

    ``date_prefix`` 为真时给该会话的**每条消息**加日期标签；
    ``sequence_prefix`` 为真时再加实际写入序号 ``[seq=NNNN]``。两者可组合。
    """
    ids = record["haystack_session_ids"]
    dates = record["haystack_dates"]
    sessions = record["haystack_sessions"]
    order = list(range(len(ids)))
    if chronological:
        order.sort(key=lambda index: (parse_day(dates[index]) or (0, 0, 0, 0, 0), index))
    question_day = parse_day(record["question_date"])
    reasons: Counter[str] = Counter()
    occurrences: Counter[str] = Counter()
    as_of_revision = 0
    admitted = 0
    duplicated = 0
    write_sequence = 0
    sequenced_sessions = 0
    for index in order:
        session_id = str(ids[index])
        messages = session_messages(sessions[index])
        if not messages:
            reasons["empty_session"] += 1
            continue
        tags: list[str] = []
        if date_prefix:
            tags.append(date_tag(dates[index]))
        if sequence_prefix:
            write_sequence += 1
            sequenced_sessions += 1
            tags.append(f"[seq={write_sequence:04d}]")
        if tags:
            prefix = " ".join(tags)
            messages = [
                SourceMessage(message.role, f"{prefix} {message.content}")
                for message in messages
            ]
        occurrences[session_id] += 1
        request_id = session_id
        if occurrences[session_id] > 1:
            # 重复 session id 在加前缀后 payload 不同，需独立 request_id 避免
            # 幂等冲突；session_id 保持不变以维持会话召回判定。
            request_id = f"{session_id}__dup{occurrences[session_id]}"
            duplicated += 1
        result = memory.add_guarded(request_id, scope, session_id, messages)
        reasons[result.decision.reason] += 1
        admitted += int(result.decision.admitted)
        day = parse_day(dates[index])
        if question_day and day and day <= question_day:
            as_of_revision = result.revision
    return {
        "n_sessions": len(ids),
        "admitted": admitted,
        "duplicated_request_ids": duplicated,
        "sequence_prefix": sequence_prefix,
        "sequenced_sessions": sequenced_sessions,
        "write_sequence_last": write_sequence,
        "reasons": dict(reasons),
        "as_of_revision": as_of_revision,
    }
