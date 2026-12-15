"""请求侧的解析与白名单校验。

题目文件里只允许出现会被真正发出去的字段: ``/add`` 用
``request_id / user_id / session_id / repo / messages``, ``/search`` 用
``query / user_id / top_k / repo / valid_at / known_at_revision / task_id /
options``。白名单之外的键一律拒绝, 尤其是评分字段 —— 这道闸门保证标准
答案不可能混进被测系统。
"""

from __future__ import annotations

from typing import Any

from benchmarks.memory_api.errors import MemoryApiCaseError

ADD_KEYS = frozenset({"request_id", "user_id", "session_id", "repo", "messages"})
MESSAGE_KEYS = frozenset({"role", "content", "timestamp"})
SEARCH_KEYS = frozenset(
    {"query", "user_id", "top_k", "repo", "valid_at", "known_at_revision", "task_id", "options"}
)
# 只允许出现在评测端元数据里、绝不允许出现在请求里的键。
ANSWER_ONLY_KEYS = frozenset(
    {
        "answer",
        "answers",
        "expected",
        "expected_city",
        "gold",
        "gold_answer",
        "hidden",
        "label",
        "oracle",
        "probe",
        "required",
        "forbidden",
        "forbidden_current",
        "forbidden_scoped",
        "forbidden_foreign",
        "allow_empty",
        "relation",
        "score",
        "scorer",
        "judge",
        "verdict",
    }
)


def require_mapping(value: Any, where: str) -> dict[str, Any]:
    """确认是 JSON 对象。"""
    if not isinstance(value, dict):
        raise MemoryApiCaseError(f"{where} must be an object")
    return value


def check_keys(
    payload: dict[str, Any],
    allowed: frozenset[str],
    where: str,
    *,
    reject_answer_fields: bool = True,
) -> None:
    """拒绝白名单之外的键; 请求侧额外拒绝评分字段。"""
    extra = sorted(set(payload) - allowed)
    if extra:
        raise MemoryApiCaseError(f"{where} has forbidden keys: {extra}")
    if not reject_answer_fields:
        return
    leaked = sorted(set(payload) & ANSWER_ONLY_KEYS)
    if leaked:
        raise MemoryApiCaseError(f"{where} leaks answer fields: {leaked}")


def parse_add(raw: Any, where: str) -> dict[str, Any]:
    """校验一条 /add 请求。"""
    payload = require_mapping(raw, where)
    check_keys(payload, ADD_KEYS, where)
    for key in ("request_id", "user_id", "session_id"):
        value = payload.get(key)
        if not isinstance(value, str) or not value.strip():
            raise MemoryApiCaseError(f"{where}.{key} must be nonempty text")
    messages = payload.get("messages")
    if not isinstance(messages, list) or not messages:
        raise MemoryApiCaseError(f"{where}.messages must be a nonempty list")
    for index, message in enumerate(messages):
        spot = f"{where}.messages[{index}]"
        item = require_mapping(message, spot)
        check_keys(item, MESSAGE_KEYS, spot)
        if not isinstance(item.get("role"), str) or not item["role"].strip():
            raise MemoryApiCaseError(f"{spot}.role must be nonempty text")
        content = item.get("content")
        if not isinstance(content, str) or not content.strip():
            raise MemoryApiCaseError(f"{spot}.content must be nonempty text")
        timestamp = item.get("timestamp")
        if timestamp is not None and (
            not isinstance(timestamp, int) or isinstance(timestamp, bool)
        ):
            raise MemoryApiCaseError(f"{spot}.timestamp must be an integer")
    return dict(payload)


def parse_search(raw: Any, where: str) -> dict[str, Any]:
    """校验一条 /search 请求（附检索点编号）。"""
    payload = require_mapping(raw, where)
    probe_id = payload.get("probe_id")
    if not isinstance(probe_id, str) or not probe_id.strip():
        raise MemoryApiCaseError(f"{where}.probe_id must be nonempty text")
    request = require_mapping(payload.get("request"), f"{where}.request")
    check_keys(request, SEARCH_KEYS, f"{where}.request")
    query = request.get("query")
    if not isinstance(query, str) or not query.strip():
        raise MemoryApiCaseError(f"{where}.request.query must be nonempty text")
    user_id = request.get("user_id")
    if not isinstance(user_id, str) or not user_id.strip():
        raise MemoryApiCaseError(f"{where}.request.user_id must be nonempty text")
    top_k = request.get("top_k", 5)
    if not isinstance(top_k, int) or isinstance(top_k, bool) or top_k < 1:
        raise MemoryApiCaseError(f"{where}.request.top_k must be a positive integer")
    revision = request.get("known_at_revision")
    if revision is not None and (
        not isinstance(revision, int) or isinstance(revision, bool) or revision < 0
    ):
        raise MemoryApiCaseError(
            f"{where}.request.known_at_revision must be a nonnegative integer"
        )
    return {"probe_id": probe_id, "request": dict(request)}


__all__ = [
    "ADD_KEYS",
    "ANSWER_ONLY_KEYS",
    "MESSAGE_KEYS",
    "SEARCH_KEYS",
    "check_keys",
    "parse_add",
    "parse_search",
    "require_mapping",
]
