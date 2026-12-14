"""RSI 审计表的只读基础设施与策略状态查询。

读路径统一走 ``mode=ro`` 连接并逐表判断存在性：没有闭环表的旧库一律返回
空列表与 ``available: false``，不会把「表不存在」升级成 500。
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from dataclasses import asdict
from pathlib import Path
from typing import Any

from dmsa.console.serializers import row_to_dict
from dmsa.errors import ConsoleError
from dmsa.gradient.replay_models import digest
from dmsa.inspect.memory_browser_data import _connect_readonly
from dmsa.memory import SearchPolicy

MAX_LIMIT = 500
MAX_EVIDENCE_PREVIEW = 20


def require_scope(scope: str) -> str:
    """校验 scope 非空；空白 scope 一律报错而不是回退到全库。"""
    if not isinstance(scope, str) or not scope.strip():
        raise ConsoleError("scope must be nonempty text")
    return scope


def bounded_limit(limit: int) -> int:
    """把读取上限收敛到 1..MAX_LIMIT。"""
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
        raise ConsoleError("limit must be a positive integer")
    return min(limit, MAX_LIMIT)


def tables(db: sqlite3.Connection) -> set[str]:
    """返回库内已存在的表名集合。"""
    return {str(row[0]) for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def rows(
    db: sqlite3.Connection, present: set[str], table: str, sql: str, values: tuple[Any, ...]
) -> list[dict[str, Any]]:
    """表存在时执行查询，否则返回空列表。"""
    if table not in present:
        return []
    return [row_to_dict(row) for row in db.execute(sql, values)]


def parse_ids(value: Any) -> list[str]:
    """把 JSON 数组列解析成字符串列表；非法内容按空处理。"""
    try:
        parsed = json.loads(str(value or "[]"))
    except (TypeError, ValueError):
        return []
    if not isinstance(parsed, list):
        return []
    return [str(item) for item in parsed]


def parse_object(value: Any) -> dict[str, Any]:
    """把 JSON 对象列解析成字典；非法内容按空处理。"""
    try:
        parsed = json.loads(str(value or "{}"))
    except (TypeError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def policy_state(path: Path, scope: str, default: SearchPolicy | None = None) -> dict[str, Any]:
    """返回 scope 的活动策略与来源；闭环表缺失时如实标记不可用。"""
    scope = require_scope(scope)
    with closing(_connect_readonly(path)) as db:
        present = tables(db)
        available = {"rsi_active", "rsi_versions"} <= present
        found = rows(
            db,
            present,
            "rsi_active",
            "SELECT v.version AS version, v.policy AS policy FROM rsi_active a "
            "JOIN rsi_versions v ON a.scope=v.scope AND a.version=v.version WHERE a.scope=?",
            (scope,),
        )
    if found:
        body = parse_object(found[0]["policy"])
        return {
            "scope": scope,
            "available": True,
            "source": "active",
            "version": str(found[0]["version"]),
            "policy": body,
            "fields": sorted(body),
        }
    body = asdict(default if default is not None else SearchPolicy())
    return {
        "scope": scope,
        "available": available,
        "source": "memory_default",
        "version": digest(body),
        "policy": body,
        "fields": sorted(body),
    }


def versions(path: Path, scope: str = "", limit: int = 100) -> dict[str, Any]:
    """返回已存储的策略版本；``scope`` 为空时列出全部 scope。"""
    limit = bounded_limit(limit)
    with closing(_connect_readonly(path)) as db:
        present = tables(db)
        available = "rsi_versions" in present
        if scope:
            sql = (
                "SELECT scope, version, policy FROM rsi_versions WHERE scope=? "
                "ORDER BY rowid DESC LIMIT ?"
            )
            values: tuple[Any, ...] = (scope, limit)
        else:
            sql = "SELECT scope, version, policy FROM rsi_versions ORDER BY rowid DESC LIMIT ?"
            values = (limit,)
        found = rows(db, present, "rsi_versions", sql, values)
        active_rows = rows(db, present, "rsi_active", "SELECT scope FROM rsi_active", ())
        active_scopes = {str(row["scope"]) for row in active_rows}
    items = [
        {
            "scope": str(row["scope"]),
            "version": str(row["version"]),
            "policy": parse_object(row["policy"]),
            "active": str(row["scope"]) in active_scopes,
        }
        for row in found
    ]
    return {"scope": scope, "available": available, "items": items, "total": len(items)}


def active(path: Path, scope: str = "") -> dict[str, Any]:
    """返回各 scope 当前激活的策略版本。"""
    with closing(_connect_readonly(path)) as db:
        present = tables(db)
        available = {"rsi_active", "rsi_versions"} <= present
        join = (
            "SELECT a.scope AS scope, a.version AS version, v.policy AS policy FROM rsi_active a "
            "JOIN rsi_versions v ON a.scope=v.scope AND a.version=v.version"
        )
        sql = f"{join} WHERE a.scope=?" if scope else join
        values: tuple[Any, ...] = (scope,) if scope else ()
        found = rows(db, present, "rsi_active", sql, values)
    items = [
        {
            "scope": str(row["scope"]),
            "version": str(row["version"]),
            "policy": parse_object(row["policy"]),
        }
        for row in found
    ]
    return {"scope": scope, "available": available, "items": items, "total": len(items)}


def events(path: Path, scope: str = "", limit: int = 100) -> dict[str, Any]:
    """返回审计事件（不含密钥与模型原始错误）。"""
    limit = bounded_limit(limit)
    with closing(_connect_readonly(path)) as db:
        present = tables(db)
        available = "rsi_events" in present
        if scope:
            sql = (
                "SELECT id, scope, kind, payload, created_at FROM rsi_events WHERE scope=? "
                "ORDER BY id DESC LIMIT ?"
            )
            values: tuple[Any, ...] = (scope, limit)
        else:
            sql = (
                "SELECT id, scope, kind, payload, created_at FROM rsi_events "
                "ORDER BY id DESC LIMIT ?"
            )
            values = (limit,)
        found = rows(db, present, "rsi_events", sql, values)
    items = [
        {
            "id": int(row["id"]),
            "scope": str(row["scope"] or ""),
            "kind": str(row["kind"]),
            "payload": parse_object(row["payload"]),
            "created_at": str(row["created_at"] or ""),
        }
        for row in found
    ]
    return {"scope": scope, "available": available, "items": items, "total": len(items)}
