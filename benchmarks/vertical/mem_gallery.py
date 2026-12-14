"""Mem-Gallery 适配层：把多会话对话与人工标注 QA 转成 LongMemEval 形状的记录.

Mem-Gallery 每个对话 JSON 含 ``multi_session_dialogues``（会话带 ``session_id`` /
``date`` / ``dialogues``）与 ``human-annotated QAs``（每题带 ``point`` /
``session_id`` / ``clue``，部分题带 ``question_image``）。

转换口径：
- 每个会话作为一个 haystack 会话，日期由 ``2024-05-12`` 转成 ``2024/05/12 00:00``；
- 一轮对话拆成 user + assistant 两条消息；带图像的轮次把 ``image_caption``
  以 ``[image] ...`` 形式拼进 user 正文，这是**纯文本降级**，不是多模态评测；
- 带 ``question_image`` 的题默认跳过（需要视觉模型），``include_image_qa`` 可打开；
- ``session_id`` 直接作为会话级 gold，因此本数据集**有**证据召回口径。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from benchmarks.vertical.errors import VerticalDatasetError


def to_iso_date(value: object) -> str:
    """把 ``2024-05-12`` 转成 ``2024/05/12 00:00``；无法解析返回空串."""
    text = str(value)
    if len(text) >= 10 and text[4] == "-" and text[7] == "-":
        return f"{text[0:4]}/{text[5:7]}/{text[8:10]} 00:00"
    return ""


def turn_messages(turn: Any) -> list[dict[str, str]]:
    """把一轮对话拆成消息列表；图像轮次降级为 ``[image] caption`` 文本."""
    if not isinstance(turn, dict):
        return []
    user = str(turn.get("user") or "").strip()
    assistant = str(turn.get("assistant") or "").strip()
    caption = str(turn.get("image_caption") or "").strip()
    if turn.get("input_image") or turn.get("image_id"):
        user = f"{user} [image] {caption}".strip()
    messages: list[dict[str, str]] = []
    if user:
        messages.append({"role": "user", "content": user})
    if assistant:
        messages.append({"role": "assistant", "content": assistant})
    return messages


def session_messages(session: Any) -> list[dict[str, str]]:
    """把一个会话的全部轮次转成消息列表."""
    messages: list[dict[str, str]] = []
    if not isinstance(session, dict):
        return messages
    dialogues = session.get("dialogues")
    turns = dialogues if isinstance(dialogues, list) else []
    for turn in turns:
        messages.extend(turn_messages(turn))
    return messages


def _haystack(dialogues: Any) -> dict[str, Any]:
    """把 ``multi_session_dialogues`` 转成 haystack 三元组."""
    session_ids: list[str] = []
    dates: list[str] = []
    sessions: list[list[dict[str, str]]] = []
    image_turns = 0
    for session in dialogues if isinstance(dialogues, list) else []:
        if not isinstance(session, dict):
            continue
        messages = session_messages(session)
        if not messages:
            continue
        session_ids.append(str(session.get("session_id") or f"S{len(session_ids)}"))
        dates.append(to_iso_date(session.get("date")))
        sessions.append(messages)
        dialogues = session.get("dialogues")
        for turn in dialogues if isinstance(dialogues, list) else []:
            if isinstance(turn, dict) and (turn.get("input_image") or turn.get("image_id")):
                image_turns += 1
    return {
        "haystack_session_ids": session_ids,
        "haystack_dates": dates,
        "haystack_sessions": sessions,
        "image_turns": image_turns,
    }


def load_mem_gallery(
    directory: str | Path,
    *,
    limit: int = 0,
    include_image_qa: bool = False,
    max_files: int = 0,
) -> list[dict[str, Any]]:
    """载入 Mem-Gallery 对话目录并转成 LongMemEval 形状的记录列表.

    Args:
        directory: ``data/dialog`` 目录。
        limit: 大于 0 时只取前 ``limit`` 条记录。
        include_image_qa: 是否保留带 ``question_image`` 的题（默认跳过）。
        max_files: 大于 0 时最多读这么多对话文件。

    Raises:
        VerticalDatasetError: 目录为空、结构不符或没有任何可用题目。
    """
    paths = sorted(Path(directory).glob("*.json"))
    if max_files > 0:
        paths = paths[:max_files]
    if not paths:
        raise VerticalDatasetError("mem-gallery dialog directory has no json files")
    records: list[dict[str, Any]] = []
    for path in paths:
        payload = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            raise VerticalDatasetError("mem-gallery dialog must be an object")
        haystack = _haystack(payload.get("multi_session_dialogues"))
        if not haystack["haystack_session_ids"]:
            continue
        question_date = next(
            (date for date in reversed(haystack["haystack_dates"]) if date), ""
        )
        known = set(haystack["haystack_session_ids"])
        qas = payload.get("human-annotated QAs")
        for index, qa in enumerate(qas if isinstance(qas, list) else []):
            if not isinstance(qa, dict):
                continue
            question = str(qa.get("question") or "").strip()
            answer = str(qa.get("answer") or "").strip()
            if not question or not answer:
                continue
            if qa.get("question_image") and not include_image_qa:
                continue
            raw_sessions = qa.get("session_id")
            gold_sessions = [
                str(item)
                for item in (raw_sessions if isinstance(raw_sessions, list) else [])
                if str(item) in known
            ]
            records.append(
                {
                    "question_id": f"{path.stem}-{index}",
                    "question_type": f"gallery-{qa.get('point')}",
                    "question": question,
                    "question_date": question_date,
                    "answer": answer,
                    "answer_session_ids": list(dict.fromkeys(gold_sessions)),
                    "haystack_session_ids": haystack["haystack_session_ids"],
                    "haystack_dates": haystack["haystack_dates"],
                    "haystack_sessions": haystack["haystack_sessions"],
                    "clue": qa.get("clue"),
                    "point": qa.get("point"),
                    "question_image": qa.get("question_image"),
                    "image_turns_in_context": haystack["image_turns"],
                    "dialog_file": path.name,
                }
            )
            if limit and len(records) >= limit:
                return records
    if not records:
        raise VerticalDatasetError("mem-gallery produced no records")
    return records
