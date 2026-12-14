"""LoCoMo 适配层：把 LoCoMo 对话转成 LongMemEval 形状的评测记录.

LoCoMo 原始结构：每个样本是 ``{"sample_id", "conversation", "qa", ...}``，
``conversation`` 里按 ``session_N`` / ``session_N_date_time`` 组织轮次，
``qa`` 里每题带 ``evidence``（形如 ``D1:3``，即第 1 个会话第 3 轮）与 ``category``。

转换后可直接复用 ``benchmarks.vertical.longmemeval`` 的写入、检索与 recency 基线，
因此本模块**不改动**任何既有评测代码。

口径提醒：
- category 5 是 adversarial（正确答案通常是"对话里没提"），各家是否计入不同，
  因此用 ``categories`` 参数显式控制，默认全部保留并写进 ``question_type``；
- ``evidence`` 为空的题（常见于 adversarial）没有会话级 gold，
  ``answer_session_ids`` 记为空列表，汇总时证据召回按"无 gold"处理。
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from benchmarks.vertical.errors import VerticalDatasetError

_MONTHS = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}
_DATETIME_RE = re.compile(
    r"(?:(?P<hour>\d{1,2}):(?P<minute>\d{2})\s*(?P<ampm>am|pm))?"
    r"\s*(?:on\s+)?(?P<day>\d{1,2})\s+(?P<month>[A-Za-z]+),?\s+(?P<year>\d{4})",
    re.IGNORECASE,
)
_SESSION_RE = re.compile(r"^session_(\d+)$")
_EVIDENCE_RE = re.compile(r"^D(\d+):\d+$")


def to_iso_date(value: object) -> str:
    """把 LoCoMo 的 ``1:56 pm on 8 May, 2023`` 转成 ``2023/05/08 13:56``.

    无法解析时返回空串，调用方据此退化为"无时间坐标"。
    """
    match = _DATETIME_RE.search(str(value))
    if not match:
        return ""
    month = _MONTHS.get(match.group("month")[:3].lower())
    if month is None:
        return ""
    hour = int(match.group("hour") or 0)
    minute = int(match.group("minute") or 0)
    ampm = (match.group("ampm") or "").lower()
    if ampm == "pm" and hour < 12:
        hour += 12
    if ampm == "am" and hour == 12:
        hour = 0
    return (
        f"{int(match.group('year')):04d}/{month:02d}/{int(match.group('day')):02d} "
        f"{hour:02d}:{minute:02d}"
    )


def session_index(key: str) -> int:
    """从 ``session_12`` 取出序号 12；不匹配时返回 0."""
    match = _SESSION_RE.match(key)
    return int(match.group(1)) if match else 0


def session_keys(conversation: dict[str, Any]) -> list[str]:
    """按会话序号升序返回带轮次的会话键（只保留真正有轮次的会话）."""
    keys = [str(key) for key in conversation if _SESSION_RE.match(str(key))]
    return sorted(keys, key=session_index)


def session_turns(session: Any) -> list[dict[str, str]]:
    """把一个会话的轮次转成 ``{"role", "content"}``，跳过无正文的轮次."""
    turns: list[dict[str, str]] = []
    for turn in session if isinstance(session, list) else []:
        if not isinstance(turn, dict):
            continue
        text = turn.get("text") or turn.get("content") or ""
        if not isinstance(text, str) or not text.strip():
            continue
        role = str(turn.get("speaker") or turn.get("role") or "user")
        turns.append({"role": role, "content": text})
    return turns


def evidence_sessions(evidence: Any) -> list[str]:
    """把 ``["D1:3", "D2:8"]`` 还原成会话键列表（去重、保序）."""
    result: list[str] = []
    for item in evidence if isinstance(evidence, list) else []:
        match = _EVIDENCE_RE.match(str(item).strip())
        if not match:
            continue
        key = f"session_{int(match.group(1))}"
        if key not in result:
            result.append(key)
    return result


def load_locomo(
    path: str | Path,
    *,
    categories: tuple[int, ...] | None = None,
    limit: int = 0,
) -> list[dict[str, Any]]:
    """载入 LoCoMo 并转成 LongMemEval 形状的记录列表.

    Args:
        path: ``locomo10.json`` 或其翻译版。
        categories: 只保留这些 category（1–5）；``None`` 表示全部。
        limit: 大于 0 时只取前 ``limit`` 条记录。

    Raises:
        VerticalDatasetError: 文件结构不符合契约或过滤后没有任何题目。
    """
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(payload, list) or not payload:
        raise VerticalDatasetError("locomo dataset must be a nonempty list")
    records: list[dict[str, Any]] = []
    for sample in payload:
        if not isinstance(sample, dict):
            raise VerticalDatasetError("locomo sample must be an object")
        conversation = sample.get("conversation")
        qa_list = sample.get("qa")
        if not isinstance(conversation, dict) or not isinstance(qa_list, list):
            raise VerticalDatasetError("locomo sample needs conversation and qa")
        keys = session_keys(conversation)
        session_ids = [str(key) for key in keys]
        dates = [to_iso_date(conversation.get(f"{key}_date_time")) for key in keys]
        sessions = [session_turns(conversation[key]) for key in keys]
        usable = [index for index, turns in enumerate(sessions) if turns]
        if not usable:
            raise VerticalDatasetError("locomo sample has no usable session turns")
        question_date = max((dates[index] for index in usable if dates[index]), default="")
        sample_id = str(sample.get("sample_id") or "locomo")
        for index, qa in enumerate(qa_list):
            if not isinstance(qa, dict):
                continue
            category = qa.get("category")
            if categories is not None and category not in categories:
                continue
            question = qa.get("question")
            if not isinstance(question, str) or not question.strip():
                continue
            answer = qa.get("answer")
            records.append(
                {
                    "question_id": f"{sample_id}-{index}",
                    "question_type": f"locomo-cat{category}",
                    "question": question,
                    "question_date": question_date,
                    "answer": str(answer) if answer is not None else "",
                    "answer_session_ids": evidence_sessions(qa.get("evidence")),
                    "haystack_session_ids": session_ids,
                    "haystack_dates": dates,
                    "haystack_sessions": sessions,
                    "category": category,
                    "sample_id": sample_id,
                    "adversarial_answer": qa.get("adversarial_answer"),
                }
            )
            if limit and len(records) >= limit:
                return records
    if not records:
        raise VerticalDatasetError("locomo dataset produced no records")
    return records
