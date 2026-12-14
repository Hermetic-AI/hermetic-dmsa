"""RSI 控制台读模型的统一入口：策略、版本、事件、轨迹、诊断、任务结果与样本。

本模块是控制台 RSI 板块的公共门面：策略状态类查询在 :mod:`rsi_store`，轨迹分页
在 :mod:`rsi_traces`，任务结果与显式标签写入在 :mod:`rsi_labels`，这里补齐诊断与
标注样本视图，并把全部公共函数重新导出，调用方只需要记住一个模块名。

``/api/facets`` 给出的是 ``user#repo`` 分区键，而 ``rsi_*`` 表的 ``scope`` 列存的是
记忆层 ``user_id``（仓库子域单独落在 ``rsi_traces.repo``），因此每个入口都先拆键
再查表，响应里的 ``scope`` 一律回显调用方传入的值。
"""

from __future__ import annotations

from contextlib import closing
from pathlib import Path
from typing import Any

from dmsa.console.services.rsi_labels import (
    FEEDBACK_KINDS,
    OUTCOMES,
)
from dmsa.console.services.rsi_labels import (
    record_feedback as _record_feedback,
)
from dmsa.console.services.rsi_labels import (
    task_results as _task_results,
)
from dmsa.console.services.rsi_store import (
    active,
    parse_ids,
    rows,
    tables,
    versions,
)
from dmsa.console.services.rsi_store import (
    events as _events,
)
from dmsa.console.services.rsi_store import (
    policy_state as _policy_state,
)
from dmsa.console.services.rsi_traces import (
    NEWEST_FEEDBACK,
    count_traces,
    resolve_page,
    scope_filter,
    trace_detail,
    traces,
    where_clause,
)
from dmsa.console.services.scope_utils import split_scope_key
from dmsa.errors import ConsoleError
from dmsa.gradient.diagnosis import diagnose
from dmsa.inspect.memory_browser_data import _connect_readonly
from dmsa.memory import SearchPolicy, scope_key

__all__ = [
    "FEEDBACK_KINDS",
    "OUTCOMES",
    "active",
    "cases",
    "diagnostics",
    "events",
    "policy_state",
    "record_feedback",
    "task_results",
    "trace_detail",
    "traces",
    "versions",
]


def _text(body: dict[str, Any], key: str) -> str:
    """取出请求体里必填的非空文本字段。"""
    value = body.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ConsoleError(f"{key} must be nonempty text")
    return value


def _optional_scope(scope: str) -> str:
    """可选 scope：空串表示全部 scope，非空时拆掉仓库子域。"""
    if not scope:
        return ""
    return split_scope_key(scope)[0]


def policy_state(path: Path, scope: str, default: SearchPolicy | None = None) -> dict[str, Any]:
    """返回 scope 的活动策略与来源；策略按 user_id 存放，仓库子域不参与过滤。"""
    user_id, _repo = scope_filter(scope)
    state = _policy_state(path, user_id, default)
    state["scope"] = scope
    return state


def events(path: Path, scope: str = "", limit: int = 100) -> dict[str, Any]:
    """返回审计事件；``scope`` 为空时列出全部 scope。"""
    found = _events(path, _optional_scope(scope), limit)
    found["scope"] = scope
    return found


def task_results(path: Path, scope: str) -> dict[str, Any]:
    """返回 scope 内如实上报的任务结果与成功失败计数。"""
    user_id, _repo = scope_filter(scope)
    found = _task_results(path, user_id)
    found["scope"] = scope
    return found


def record_feedback(path: Path, body: dict[str, Any]) -> dict[str, Any]:
    """写入调用方显式给出的标签；``scope`` 允许是 ``user#repo`` 分区键。"""
    if not isinstance(body, dict):
        raise ConsoleError("request body must be an object")
    payload = dict(body)
    scope = _text(payload, "scope")
    payload["scope"] = split_scope_key(scope)[0]
    saved = _record_feedback(path, payload)
    saved["scope"] = scope
    return saved


def diagnostics(path: Path, scope: str) -> dict[str, Any]:
    """返回 scope 内达到提案门槛的失败诊断与原始反馈计数。"""
    user_id, repo = scope_filter(scope)
    clause, values = where_clause(user_id, repo, "")
    with closing(_connect_readonly(path)) as db:
        present = tables(db)
        available = {"rsi_traces", "rsi_feedback"} <= present
        found = rows(
            db,
            present,
            "rsi_feedback",
            "SELECT f.kind AS kind, f.outcome AS outcome, COALESCE(t.task_id, t.id) AS slice_id "
            f"FROM rsi_traces t {NEWEST_FEEDBACK}{clause}",
            values,
        )
    counts: dict[str, dict[str, int]] = {}
    for row in found:
        bucket = counts.setdefault(str(row["kind"]), {"failures": 0, "success": 0})
        if str(row["outcome"]) == "failure":
            bucket["failures"] += 1
        else:
            bucket["success"] += 1
    triples = tuple((str(r["kind"]), str(r["outcome"]), str(r["slice_id"])) for r in found)
    diagnoses = diagnose(triples)
    return {
        "scope": scope,
        "available": available,
        "labeled_traces": len(found),
        "feedback": counts,
        "diagnoses": [
            {
                "kind": item.kind,
                "failures": item.failures,
                "success_counterexamples": item.success_counterexamples,
                "slices": item.slices,
            }
            for item in diagnoses
        ],
    }


def cases(
    path: Path,
    scope: str,
    page: int | str | None = None,
    page_size: int | str | None = None,
    limit: int = 200,
) -> dict[str, Any]:
    """返回 scope 内可回放的标注样本（轨迹 + 命中 + 显式标签）。

    与轨迹列表一样在 SQL 层分页并返回真实总数；``limit`` 仅为旧调用保留，
    不再先截断 200 条后分页。``replay_ready`` 是同一过滤条件下的可回放总数。
    """
    user_id, repo = scope_filter(scope)
    params = resolve_page(page, page_size, limit if page_size in (None, "") else None)
    clause, values = where_clause(user_id, repo, "labeled")
    with closing(_connect_readonly(path)) as db:
        present = tables(db)
        available = {"rsi_traces", "rsi_feedback"} <= present
        if not available:
            return {
                "scope": scope,
                "available": False,
                "items": [],
                "total": 0,
                "page": params.page,
                "page_size": params.page_size,
                "pages": 1,
                "replay_ready": 0,
            }
        total = count_traces(db, present, clause, values)
        ready = rows(
            db,
            present,
            "rsi_traces",
            f"SELECT COUNT(*) AS total FROM rsi_traces t {NEWEST_FEEDBACK}{clause} "
            "AND f.relevant IS NOT NULL AND f.relevant != '[]'",
            values,
        )
        replay_ready = int(ready[0]["total"]) if ready else 0
        found = rows(
            db,
            present,
            "rsi_traces",
            "SELECT t.id AS id, t.query AS query, t.top_k AS top_k, t.hits AS hits, "
            "t.task_id AS task_id, t.repo AS repo, t.corpus_hash AS corpus_hash, "
            "t.created_at AS created_at, f.outcome AS outcome, f.kind AS kind, "
            f"f.relevant AS relevant FROM rsi_traces t {NEWEST_FEEDBACK}{clause} "
            "ORDER BY t.rowid DESC LIMIT ? OFFSET ?",
            (*values, params.page_size, params.offset),
        )
    items: list[dict[str, Any]] = []
    for row in found:
        relevant = parse_ids(row["relevant"])
        items.append(
            {
                "case_id": str(row["id"]),
                "trace_id": str(row["id"]),
                "user_id": scope_key(user_id, str(row["repo"] or "")),
                "query": str(row["query"]),
                "hits": parse_ids(row["hits"]),
                "relevant_ids": relevant,
                "slice": str(row["kind"] or ""),
                "noise_group": "default",
                "top_k": int(row["top_k"] or 0),
                "repo": str(row["repo"] or ""),
                "task_id": str(row["task_id"] or ""),
                "corpus_hash": str(row["corpus_hash"] or ""),
                "created_at": str(row["created_at"] or ""),
                "labeled": True,
                "outcome": str(row["outcome"] or ""),
                "kind": str(row["kind"] or ""),
                "replay_ready": bool(relevant),
            }
        )
    return {
        "scope": scope,
        "available": available,
        "items": items,
        "total": total,
        "page": params.page,
        "page_size": params.page_size,
        "pages": max(1, (total + params.page_size - 1) // params.page_size),
        "replay_ready": replay_ready,
    }
