"""检索轨迹读模型：服务端分页、仓库子域过滤与最新标签去重。

``rsi_traces.scope`` 由 :meth:`dmsa.gradient.integrated.IntegratedRSI.search` 原样写入
记忆层的 ``user_id``，仓库子域单独落在 ``repo`` 列，因此控制台收到的分区键
（``user#repo``）必须先拆回两个维度再查表。旧库的 ``rsi_feedback`` 可能没有
``trace_id`` 主键约束，同一条轨迹出现多行标签时只关联最新一行，保证一条轨迹
永远只占一行、``total`` 永远是真实计数。
"""

from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any

from dmsa.console.pagination import PageParams, parse_page
from dmsa.console.services.rsi_store import (
    MAX_EVIDENCE_PREVIEW,
    parse_ids,
    require_scope,
    rows,
    tables,
)
from dmsa.console.services.scope_utils import split_scope_key
from dmsa.errors import ConsoleError
from dmsa.inspect.memory_browser_data import _connect_readonly

_LABEL_FILTERS = {"": "", "1": "labeled", "true": "labeled", "0": "unlabeled", "false": "unlabeled"}
#: 每条轨迹只关联最新一行标签；``created_at`` 相同或缺失时退回 ``rowid`` 顺序。
_NEWEST_ROW = (
    "f.rowid = (SELECT f2.rowid FROM rsi_feedback f2 WHERE f2.trace_id = t.id "
    "ORDER BY f2.created_at DESC, f2.rowid DESC LIMIT 1)"
)
NEWEST_FEEDBACK = f"JOIN rsi_feedback f ON {_NEWEST_ROW}"
NEWEST_FEEDBACK_LEFT = f"LEFT JOIN rsi_feedback f ON {_NEWEST_ROW}"
TRACE_COLUMNS = (
    "SELECT t.id AS id, t.query AS query, t.top_k AS top_k, t.hits AS hits, "
    "t.policy AS policy, t.task_id AS task_id, t.corpus_hash AS corpus_hash, "
    "t.repo AS repo, t.created_at AS created_at, f.outcome AS outcome, "
    "f.kind AS kind, f.relevant AS relevant FROM rsi_traces t "
)
_TASK_RESULT_COLUMNS = (
    "SELECT task_id, trace_id, outcome, tests_passed, files_changed, tokens, "
    "latency_ms, detail, created_at FROM rsi_task_results WHERE scope=? AND trace_id=? "
    "ORDER BY created_at DESC LIMIT 1"
)


def label_state(labeled: str) -> str:
    """把 ``labeled`` 查询参数规整成 ``''``/``labeled``/``unlabeled``。"""
    state = _LABEL_FILTERS.get(str(labeled).strip().lower())
    if state is None:
        raise ConsoleError("labeled must be one of '', 1, 0, true or false")
    return state


def scope_filter(scope: str) -> tuple[str, str]:
    """把分区键拆成 ``(user_id, repo)``；``rsi_*`` 表的 ``scope`` 列存的是 user_id。"""
    return split_scope_key(require_scope(scope))


def where_clause(user_id: str, repo: str, state: str) -> tuple[str, tuple[Any, ...]]:
    """组装轨迹过滤条件：scope 必填，仓库子域与标签状态按需追加。"""
    clause = " WHERE t.scope=?"
    values: list[Any] = [user_id]
    if repo:
        clause += " AND t.repo=?"
        values.append(repo)
    if state == "labeled":
        clause += " AND f.trace_id IS NOT NULL"
    elif state == "unlabeled":
        clause += " AND f.trace_id IS NULL"
    return clause, tuple(values)


def resolve_page(
    page: int | str | None, page_size: int | str | None, limit: int | str | None
) -> PageParams:
    """解析分页参数；只给 ``limit`` 时按 ``page_size=limit`` 处理（向后兼容）。"""
    if page_size in (None, "") and limit is not None:
        page_size = limit
    return parse_page(page, page_size)


def page_envelope(
    scope: str, available: bool, items: list[dict[str, Any]], total: int, params: PageParams
) -> dict[str, Any]:
    """组装与 :func:`dmsa.console.pagination.paginate` 同形的分页信封。"""
    return {
        "scope": scope,
        "available": available,
        "items": items,
        "total": total,
        "page": params.page,
        "page_size": params.page_size,
        "pages": max(1, (total + params.page_size - 1) // params.page_size),
    }


def trace_item(row: dict[str, Any]) -> dict[str, Any]:
    """把轨迹行转换成带标签状态的可序列化字典。"""
    outcome = row.get("outcome")
    kind = row.get("kind")
    return {
        "trace_id": str(row["id"]),
        "query": str(row["query"]),
        "top_k": int(row["top_k"] or 0),
        "hits": parse_ids(row["hits"]),
        "policy": str(row["policy"] or ""),
        "task_id": str(row["task_id"] or ""),
        "corpus_hash": str(row["corpus_hash"] or ""),
        "repo": str(row["repo"] or ""),
        "created_at": str(row["created_at"] or ""),
        "labeled": outcome is not None,
        "outcome": str(outcome) if outcome is not None else "",
        "kind": str(kind) if kind is not None else "",
        "relevant_ids": parse_ids(row["relevant"]),
    }


def count_traces(
    db: sqlite3.Connection, present: set[str], clause: str, values: tuple[Any, ...]
) -> int:
    """按同一过滤条件做真实计数；表缺失时按零处理。"""
    sql = f"SELECT COUNT(*) AS total FROM rsi_traces t {NEWEST_FEEDBACK_LEFT}{clause}"
    found = rows(db, present, "rsi_traces", sql, values)
    return int(found[0]["total"]) if found else 0


def traces(
    path: Path,
    scope: str,
    labeled: str = "",
    page: int | str | None = None,
    page_size: int | str | None = None,
    limit: int | str | None = None,
) -> dict[str, Any]:
    """服务端分页返回 scope 内的检索轨迹与已有标签状态。

    ``total`` 是同一过滤条件下的真实行数，不是当前页长度；闭环表缺失时返回
    ``available: false`` 与空信封，而不是把「表不存在」升级成 500。
    """
    user_id, repo = scope_filter(scope)
    params = resolve_page(page, page_size, limit)
    state = label_state(labeled)
    with closing(_connect_readonly(path)) as db:
        present = tables(db)
        available = "rsi_traces" in present
        if "rsi_feedback" not in present:
            return page_envelope(scope, available, [], 0, params)
        clause, values = where_clause(user_id, repo, state)
        total = count_traces(db, present, clause, values)
        sql = (
            f"{TRACE_COLUMNS}{NEWEST_FEEDBACK_LEFT}{clause} "
            "ORDER BY t.created_at DESC, t.rowid DESC LIMIT ? OFFSET ?"
        )
        found = rows(db, present, "rsi_traces", sql, (*values, params.page_size, params.offset))
    return page_envelope(scope, available, [trace_item(row) for row in found], total, params)


def trace_detail(path: Path, scope: str, trace_id: str) -> dict[str, Any]:
    """返回单条轨迹的命中证据预览、标签与任务结果。"""
    user_id, repo = scope_filter(scope)
    if not isinstance(trace_id, str) or not trace_id.strip():
        raise ConsoleError("trace_id must be nonempty text")
    clause, values = where_clause(user_id, repo, "")
    with closing(_connect_readonly(path)) as db:
        present = tables(db)
        sql = f"{TRACE_COLUMNS}{NEWEST_FEEDBACK_LEFT}{clause} AND t.id=?"
        found = rows(db, present, "rsi_traces", sql, (*values, trace_id))
        if not found:
            raise ConsoleError("unknown scoped trace")
        item = trace_item(found[0])
        hits = item["hits"][:MAX_EVIDENCE_PREVIEW]
        if hits and "chunks" in present:
            marks = ",".join("?" for _ in hits)
            item["evidence"] = rows(
                db,
                present,
                "chunks",
                "SELECT id, role, substr(text, 1, 160) AS preview FROM chunks "
                f"WHERE id IN ({marks})",
                tuple(hits),
            )
        else:
            item["evidence"] = []
        item["task_result"] = rows(
            db, present, "rsi_task_results", _TASK_RESULT_COLUMNS, (user_id, trace_id)
        )
    return item
