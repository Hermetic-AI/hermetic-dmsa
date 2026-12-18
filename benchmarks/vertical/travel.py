"""差旅记忆数据集（trip_arc）到垂直评测 record 的适配层。

fh-travel-memory-eval 的差旅数据集用 ``manifest.json`` + ``arcs.jsonl`` 描述
"一条用户旅程 + 若干探针"。本模块把它转成 :mod:`benchmarks.vertical` 统一的
record 契约，并把槽位级金标挂在 ``travel`` 字段上，供槽位级指标使用。

边界：金标只用于判分，**不进入被测系统**；本模块不修改任何第三方数据文件。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from benchmarks.vertical.errors import VerticalDatasetError

# 槽位名里出现这些词，说明该槽位期望的是"排除"语义（期望值不应被选用）。
EXCLUSION_SLOT_MARKERS = ("exclusion", "exclude", "avoid", "disallow")


def _day(value: object) -> str:
    """把 ISO 或斜杠日期转成 ``YYYY/MM/DD``；解析不出来返回空串。"""
    text = str(value or "").strip()
    if not text:
        return ""
    if "T" in text:
        text = text.split("T", 1)[0]
    elif " " in text:
        text = text.split(" ", 1)[0]
    parts = text.replace("/", "-").split("-")
    if len(parts) < 3:
        return ""
    try:
        year, month, day = int(parts[0]), int(parts[1]), int(parts[2])
    except ValueError:
        return ""
    return f"{year:04d}/{month:02d}/{day:02d}"


def _turn_sessions(arc: dict[str, Any]) -> tuple[list[str], list[str], list[list[dict[str, str]]]]:
    """把一条旅程的 turn 切成会话。

    返回 (会话 id, 会话日期, 会话消息)。有 ``session_id`` 的 turn 归到同一会话，
    没有的每个 turn 自成一个会话，保证写入顺序与原始顺序一致。
    """
    fallback_day = _day((arc.get("context") or {}).get("evaluation_time"))
    ids: list[str] = []
    dates: list[str] = []
    sessions: list[list[dict[str, str]]] = []
    index_by_id: dict[str, int] = {}
    for turn in arc.get("turns") or []:
        messages: list[dict[str, str]] = []
        user = str(turn.get("user") or "").strip()
        assistant = str(turn.get("assistant") or "").strip()
        if user:
            messages.append({"role": "user", "content": user})
        if assistant:
            messages.append({"role": "assistant", "content": assistant})
        if not messages:
            continue
        session_id = str(turn.get("session_id") or "").strip()
        if not session_id:
            session_id = str(turn.get("turn_id") or f"{arc.get('arc_id', 'arc')}-turn")
        day = _day(turn.get("timestamp")) or fallback_day
        if session_id in index_by_id:
            position = index_by_id[session_id]
            sessions[position].extend(messages)
            if not dates[position]:
                dates[position] = day
            continue
        index_by_id[session_id] = len(ids)
        ids.append(session_id)
        dates.append(day)
        sessions.append(messages)
    return ids, dates, sessions


def _slot_gold(arc: dict[str, Any], question_day: str) -> dict[str, dict[str, Any]]:
    """汇总槽位级金标：当前有效值、已被取代的旧值、过期值、已删除值。"""
    slots: dict[str, dict[str, Any]] = {}
    for turn in arc.get("turns") or []:
        for write in turn.get("gold_writes") or []:
            fact = write.get("fact") or {}
            slot = str(fact.get("slot_key") or "").strip()
            if not slot:
                continue
            value = str(fact.get("value") or "").strip()
            operation = str(write.get("operation") or "upsert")
            entry = slots.setdefault(
                slot,
                {
                    "values": [],
                    "current": None,
                    "superseded": [],
                    "expired": [],
                    "deleted_values": [],
                    "evidence": [],
                },
            )
            if operation == "delete":
                if value and value not in entry["deleted_values"]:
                    entry["deleted_values"].append(value)
                if entry["current"] == value:
                    entry["current"] = None
                continue
            if not value:
                continue
            if value not in entry["values"]:
                entry["values"].append(value)
            if entry["current"] is not None and entry["current"] != value:
                entry["superseded"].append(entry["current"])
            entry["current"] = value
            valid_to = str(fact.get("valid_to") or "")
            if valid_to and question_day and valid_to < question_day.replace("/", "-"):
                entry["expired"].append(value)
            evidence = str(fact.get("evidence") or "").strip()
            if evidence and evidence not in entry["evidence"]:
                entry["evidence"].append(evidence)
    return slots


def _answer_sessions(
    arc: dict[str, Any],
    probe: dict[str, Any],
    slots: dict[str, dict[str, Any]],
    session_ids: list[str],
    turn_to_session: dict[str, str],
) -> tuple[list[str], str]:
    """判定金标证据会话，并返回判定来源（便于审计）。"""
    relevant_sessions = [str(item) for item in probe.get("relevant_sessions") or [] if str(item)]
    if relevant_sessions:
        return relevant_sessions, "relevant_sessions"
    relevant_turns = [str(item) for item in probe.get("relevant_turns") or [] if str(item)]
    if relevant_turns:
        turn_sessions = [
            turn_to_session[turn] for turn in relevant_turns if turn in turn_to_session
        ]
        if turn_sessions:
            return list(dict.fromkeys(turn_sessions)), "relevant_turns"
    wanted = set(probe.get("expected_adopted_slots") or []) | set(
        probe.get("expected_ignored_slots") or []
    ) | set(probe.get("relevant_slots") or [])
    derived: list[str] = []
    for turn in arc.get("turns") or []:
        turn_id = str(turn.get("turn_id") or "")
        for write in turn.get("gold_writes") or []:
            fact = write.get("fact") or {}
            if str(fact.get("slot_key") or "") not in wanted:
                continue
            session_id = turn_to_session.get(turn_id)
            if session_id and session_id not in derived:
                derived.append(session_id)
    if derived:
        return derived, "slot_gold"
    return list(session_ids), "all_sessions"


def load_travel(path: str | Path) -> list[dict[str, Any]]:
    """载入差旅数据集目录，产出垂直评测 record 列表。"""
    root = Path(path)
    arcs_path = root / "arcs.jsonl" if root.is_dir() else root
    if not arcs_path.is_file():
        raise VerticalDatasetError(f"差旅数据集缺少 arcs.jsonl：{arcs_path}")
    records: list[dict[str, Any]] = []
    for line_no, line in enumerate(arcs_path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            arc = json.loads(line)
        except json.JSONDecodeError as exc:
            raise VerticalDatasetError(f"arcs.jsonl 第 {line_no} 行不是合法 JSON：{exc}") from exc
        records.extend(_arc_records(arc))
    if not records:
        raise VerticalDatasetError(f"差旅数据集没有可评测的探针：{arcs_path}")
    return records


def _arc_records(arc: dict[str, Any]) -> list[dict[str, Any]]:
    """把一条旅程的每个探针转成一条评测 record。"""
    arc_id = str(arc.get("arc_id") or "")
    session_ids, session_dates, sessions = _turn_sessions(arc)
    turn_to_session: dict[str, str] = {}
    for index, turn in enumerate(arc.get("turns") or []):
        turn_id = str(turn.get("turn_id") or "")
        if not turn_id:
            continue
        explicit = str(turn.get("session_id") or "").strip()
        turn_to_session[turn_id] = explicit if explicit else session_ids[index]
    records: list[dict[str, Any]] = []
    for probe in arc.get("probes") or []:
        question_day = _day(probe.get("evaluation_time")) or _day(
            (arc.get("context") or {}).get("evaluation_time")
        )
        slots = _slot_gold(arc, question_day)
        answer_sessions, gold_source = _answer_sessions(
            arc, probe, slots, session_ids, turn_to_session
        )
        records.append(
            {
                "question_id": f"{arc_id}/{probe.get('probe_id', 'p')}",
                "question_type": str(probe.get("question_type") or "travel"),
                "question": str(probe.get("query") or ""),
                "question_date": question_day,
                "answer_session_ids": answer_sessions,
                "haystack_session_ids": session_ids,
                "haystack_dates": session_dates,
                "haystack_sessions": sessions,
                "answer": probe.get("expected_answer"),
                "travel": {
                    "arc_id": arc_id,
                    "scenario": str(arc.get("scenario") or ""),
                    "split": str(arc.get("split") or ""),
                    "gold_session_source": gold_source,
                    "slots": slots,
                    "forbidden_values": [str(item) for item in probe.get("forbidden_values") or []],
                    "expected_adopted_slots": [
                        str(item) for item in probe.get("expected_adopted_slots") or []
                    ],
                    "expected_ignored_slots": [
                        str(item) for item in probe.get("expected_ignored_slots") or []
                    ],
                    "relevant_slots": [str(item) for item in probe.get("relevant_slots") or []],
                    "answerable": bool(probe.get("answerable", True)),
                    "answer_aliases": [str(item) for item in probe.get("answer_aliases") or []],
                    "answer_metric": str(probe.get("answer_metric") or "auto"),
                },
            }
        )
    return records


def is_exclusion_slot(slot: str) -> bool:
    """该槽位是否为"排除"语义（期望值不应被选用）。"""
    lowered = slot.casefold()
    return any(marker in lowered for marker in EXCLUSION_SLOT_MARKERS)
