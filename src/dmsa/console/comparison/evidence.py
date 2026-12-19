"""留出题标签与可见历史分离。证据编号从 1 开始，按原始消息顺序计。"""

from __future__ import annotations

from datetime import date
from typing import Any

from dmsa.console.comparison.store import Json
from dmsa.errors import ConsoleError


def history(case: Json) -> list[list[Any]]:
    """保留每个输入会话的边界。"""
    sessions = []
    for session in case["sessions"]:
        if isinstance(session, dict):
            session = session.get("turns", session.get("messages", session))
        sessions.append(session if isinstance(session, list) else [session])
    return sessions


def visible(case: Json) -> tuple[list[Any], list[int], list[int], dict[str, int]]:
    """只读查询授权信息与消息元数据，不读取标签或参考答案。"""
    ctx = case.get("context", {})
    turns, indices, boundaries = [], [], []
    skipped: dict[str, int] = {}
    pos = 0
    for index, session in enumerate(history(case)):
        for turn in session:
            pos += 1
            props = turn if isinstance(turn, dict) else {}
            reason = ""
            for key in ("owner", "business", "occasion"):
                if key in props and props[key] != ctx.get(key):
                    reason = key
                    break
            day = ctx.get("as_of")
            if props.get("at") and day and props["at"] > day:
                reason = "future"
            if props.get("until") and (not day or props["until"] < day):
                reason = "expired"
            if reason:
                skipped[reason] = skipped.get(reason, 0) + 1
            else:
                indices.append(pos)
                boundaries.append(index)
                turns.append(turn)
    return turns, indices, boundaries, skipped


def validate_labels(row: Json) -> None:
    """冻结时拦截错绑、漏标和越权的上界证据。"""
    ctx = row.get("context", {})
    if not isinstance(ctx, dict) or set(ctx) - {"owner", "business", "occasion", "as_of"}:
        raise ConsoleError("invalid query context")
    for item in [ctx, *(t for s in history(row) for t in s if isinstance(t, dict))]:
        for key in ("owner", "business", "occasion"):
            if key in item and (not isinstance(item[key], str) or not item[key].strip()):
                raise ConsoleError("invalid scope")
        for key in ("at", "until", "as_of"):
            if key in item:
                try:
                    if date.fromisoformat(item[key]).isoformat() != item[key]:
                        raise ConsoleError("invalid date")
                except (ValueError, TypeError) as exc:
                    raise ConsoleError("invalid date") from exc
        if "until" in item and "at" in item and item["at"] > item["until"]:
            raise ConsoleError("invalid interval")
    if "rubric" not in row:
        return
    label = row["rubric"]
    if (
        not isinstance(label, dict)
        or label.get("case_id") != row["case_id"]
        or set(label)
        - {"case_id", "required", "forbidden", "evidence", "stale", "abstain", "reviewed"}
    ):
        raise ConsoleError("invalid evidence rubric")
    required = label.get("required")
    forbidden = label.get("forbidden", [])
    if (
        not isinstance(required, list)
        or not isinstance(forbidden, list)
        or any(not isinstance(g, list) or not g for g in required)
        or any(not isinstance(a, str) or not a.strip() for g in [*required, forbidden] for a in g)
        or any(type(label.get(k, False)) is not bool for k in ("abstain", "reviewed"))
        or bool(required) == bool(label.get("abstain"))
    ):
        raise ConsoleError("invalid answer slots")
    count = sum(map(len, history(row)))
    for key in ("evidence", "stale"):
        values = label.get(key)
        if (
            not isinstance(values, list)
            or any(type(i) is not int or not 1 <= i <= count for i in values)
            or len(values) != len(set(values))
        ):
            raise ConsoleError("invalid evidence positions")
    ids = set(label["evidence"])
    if (
        (required and not ids)
        or ids.intersection(label["stale"])
        or not ids.issubset(visible(row)[1])
    ):
        raise ConsoleError("inconsistent or unauthorized evidence")
