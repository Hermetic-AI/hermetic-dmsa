"""反事实题库的构造辅助。

只放构造请求与标准答案的小工具, 与具体题目分开, 便于逐题阅读。
"""

from __future__ import annotations

from typing import Any


def _add(request_id: str, content: str, user: str = "test", session: str = "s") -> dict[str, Any]:
    """一条 /add 请求。"""
    return {
        "request_id": request_id,
        "user_id": user,
        "session_id": session,
        "repo": "",
        "messages": [{"role": "user", "content": content}],
    }


def _search(
    probe_id: str,
    query: str,
    user: str = "test",
    top_k: int = 5,
    known_at_revision: int | None = None,
    valid_at: str | None = None,
) -> dict[str, Any]:
    """一条 /search 请求。"""
    request: dict[str, Any] = {"query": query, "user_id": user, "top_k": top_k, "repo": ""}
    if known_at_revision is not None:
        request["known_at_revision"] = known_at_revision
    if valid_at is not None:
        request["valid_at"] = valid_at
    return {"probe_id": probe_id, "request": request}


def _side(adds: list[dict[str, Any]], searches: list[dict[str, Any]]) -> dict[str, Any]:
    """一侧的请求集合。"""
    return {"adds": adds, "searches": searches}


def _gold_probe(
    required: list[list[str]] | None = None,
    optional: list[list[str]] | None = None,
    limit_tokens: list[str] | None = None,
    forbidden_current: list[str] | None = None,
    forbidden_scoped: list[str] | None = None,
    forbidden_foreign: list[str] | None = None,
    allow_empty: bool = False,
    view: str = "current",
) -> dict[str, Any]:
    """一条标准答案。"""
    payload: dict[str, Any] = {"required": required or [], "view": view}
    if optional:
        payload["optional"] = optional
    if limit_tokens:
        payload["limit_tokens"] = limit_tokens
    if forbidden_current:
        payload["forbidden_current"] = forbidden_current
    if forbidden_scoped:
        payload["forbidden_scoped"] = forbidden_scoped
    if forbidden_foreign:
        payload["forbidden_foreign"] = forbidden_foreign
    if allow_empty:
        payload["allow_empty"] = True
    return payload


def _probe_gold(probes: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """一侧的标准答案集合。"""
    return {"probes": probes}


def _case(
    case_id: str,
    family: str,
    relation: str,
    variable: str,
    left: dict[str, Any],
    right: dict[str, Any],
    left_gold: dict[str, Any],
    right_gold: dict[str, Any],
    directions: list[str] | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """一道题与其标准答案。"""
    case = {
        "case_id": case_id,
        "family": family,
        "relation": relation,
        "variable": variable,
        "directions": directions or [],
        "left": left,
        "right": right,
    }
    gold = {
        "case_id": case_id,
        "relation": relation,
        "left": left_gold,
        "right": right_gold,
    }
    return case, gold


__all__ = [
    "_add",
    "_case",
    "_gold_probe",
    "_probe_gold",
    "_search",
    "_side",
]
