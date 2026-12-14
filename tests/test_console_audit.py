"""控制台审计流水：存储、动作 / 操作者派生与表结构。

HTTP 层（中间件留痕与 /api/audit 接口）见 :mod:`tests.test_console_audit_http`。
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from dmsa.console.pagination import parse_page
from dmsa.console.services.console_audit import (
    AUDIT_FILE,
    TABLE,
    AuditFilters,
    ConsoleAuditStore,
    derive_action,
    derive_actor,
    extract_detail,
    extract_scope,
)

ROW_KEYS = {
    "id",
    "created_at",
    "actor",
    "action",
    "method",
    "path",
    "scope",
    "status",
    "ok",
    "duration_ms",
    "detail",
}


def _store(tmp_path: Path) -> ConsoleAuditStore:
    """构造落在临时目录里的审计存储。"""
    return ConsoleAuditStore(tmp_path / "nested" / AUDIT_FILE)


def _row(**overrides: Any) -> dict[str, Any]:
    """构造一条审计记录。"""
    row: dict[str, Any] = {
        "created_at": "2026-12-06T00:00:00.000+00:00",
        "actor": "local",
        "action": "http.post",
        "method": "POST",
        "path": "/api/memories",
        "scope": "repo-a",
        "status": 200,
        "ok": 1,
        "duration_ms": 3,
        "detail": "",
    }
    row.update(overrides)
    return row


# --------------------------------------------------------------------------- 存储


def test_append_persists_row_shape(tmp_path: Path) -> None:
    """追加一行后能按统一分页信封读回，字段与表结构一致。"""
    store = _store(tmp_path)

    store.append(_row())

    body = store.page(AuditFilters(), parse_page(None, None))
    assert body["available"] is True
    assert body["total"] == 1
    assert body["page"] == 1
    assert body["page_size"] == 40
    assert body["pages"] == 1
    item = body["items"][0]
    assert set(item) == ROW_KEYS
    assert item["action"] == "http.post"
    assert item["ok"] is True
    assert item["status"] == 200
    assert item["duration_ms"] == 3
    assert item["scope"] == "repo-a"


def test_rows_are_returned_newest_first(tmp_path: Path) -> None:
    """审计流水只追加，倒序返回时最后写入的一行排在最前。"""
    store = _store(tmp_path)

    store.append(_row(action="http.post"))
    store.append(_row(action="governance.forget"))

    items = store.page(AuditFilters(), parse_page(None, None))["items"]
    assert [item["action"] for item in items] == ["governance.forget", "http.post"]


def test_filters_narrow_by_action_scope_and_status(tmp_path: Path) -> None:
    """动作、作用域与状态码过滤都是精确匹配。"""
    store = _store(tmp_path)
    store.append(_row(action="governance.forget", scope="repo-a", status=200))
    store.append(_row(action="governance.forget", scope="repo-b", status=403, ok=0))
    store.append(_row(action="http.post", scope="repo-a", status=200))

    by_action = store.page(AuditFilters(action="governance.forget"), parse_page(None, None))
    by_scope = store.page(AuditFilters(scope="repo-b"), parse_page(None, None))
    by_status = store.page(AuditFilters(status=403), parse_page(None, None))

    assert by_action["total"] == 2
    assert by_scope["total"] == 1
    assert by_scope["items"][0]["scope"] == "repo-b"
    assert by_status["total"] == 1
    assert by_status["items"][0]["ok"] is False


def test_page_beyond_last_page_keeps_total(tmp_path: Path) -> None:
    """越界页返回空 items，但 total 与 pages 仍是真实计数。"""
    store = _store(tmp_path)
    store.append(_row())
    store.append(_row())

    body = store.page(AuditFilters(), parse_page("3", "1"))

    assert body["items"] == []
    assert body["total"] == 2
    assert body["pages"] == 2


def test_store_is_unavailable_when_path_is_a_directory(tmp_path: Path) -> None:
    """库路径不可用时降级为 available=false，写入与读取都不抛错。"""
    blocked = tmp_path / "blocked"
    blocked.mkdir()
    store = ConsoleAuditStore(blocked)

    store.append(_row())
    body = store.page(AuditFilters(), parse_page(None, None))

    assert store.available is False
    assert body["available"] is False
    assert body["items"] == []
    assert body["total"] == 0


def test_write_failure_never_raises(tmp_path: Path) -> None:
    """初始化成功之后库被破坏时，追加只记 warning，不抛错。"""
    path = tmp_path / AUDIT_FILE
    store = ConsoleAuditStore(path)
    path.unlink()
    path.mkdir()

    store.append(_row())

    assert store.available is True


def test_table_is_created_with_expected_columns(tmp_path: Path) -> None:
    """表结构与约定一致：id 自增主键，其余列可空。"""
    import sqlite3
    from contextlib import closing

    path = tmp_path / AUDIT_FILE
    ConsoleAuditStore(path)

    with closing(sqlite3.connect(path)) as db:
        columns = [row[1] for row in db.execute(f"PRAGMA table_info({TABLE})")]

    assert columns == [
        "id",
        "created_at",
        "actor",
        "action",
        "method",
        "path",
        "scope",
        "status",
        "ok",
        "duration_ms",
        "detail",
    ]


# --------------------------------------------------------------------------- 派生


@pytest.mark.parametrize(
    ("method", "path", "expected"),
    [
        ("POST", "/api/governance/forget", "governance.forget"),
        ("POST", "/api/governance/forget/", "governance.forget"),
        ("POST", "/api/eval/jobs/1730000000-abcd/cancel", "eval.jobs.cancel"),
        ("GET", "/api/governance/forget", "http.get"),
        ("POST", "/api/eval/jobs/1730000000-abcd", "http.post"),
        ("DELETE", "/api/memories/1", "http.delete"),
        ("PATCH", "/api/rsi/policy", "http.patch"),
    ],
)
def test_derive_action(method: str, path: str, expected: str) -> None:
    """动作派生：两个命名接口之外一律退化成 http.<method>。"""
    assert derive_action(method, path) == expected


def test_derive_actor_hashes_bearer_token() -> None:
    """bearer 令牌只落哈希前缀，无令牌或非 bearer 方案记为 local。"""
    digest = hashlib.sha256(b"s3cret").hexdigest()[:8]

    assert derive_actor("Bearer s3cret") == f"token:{digest}"
    assert derive_actor("bearer  s3cret") == f"token:{digest}"
    assert derive_actor("") == "local"
    assert derive_actor("Basic dXNlcjpwYXNz") == "local"
    assert derive_actor("Bearer ") == "local"


def test_extract_scope_prefers_body_then_query() -> None:
    """请求体里的 scope 优先；无法解析或缺失时回退到查询串。"""
    body = json.dumps({"scope": "repo-a", "floor": 0.5}).encode("utf-8")

    assert extract_scope("from-query", body) == "repo-a"
    assert extract_scope("from-query", b"") == "from-query"
    assert extract_scope("from-query", b"not json") == "from-query"
    assert extract_scope("from-query", b'["scope"]') == "from-query"
    assert extract_scope("from-query", b'{"scope": 7}') == "from-query"


def test_extract_detail_reads_error_reason() -> None:
    """错误响应体只取 detail 文本，并按上限截断。"""
    assert extract_detail(b'{"detail": "capability disabled"}') == "capability disabled"
    assert extract_detail(b"") == ""
    assert extract_detail(b"<html>") == ""
    assert extract_detail(b'{"detail": 7}') == ""
    assert extract_detail(json.dumps({"detail": "x" * 900}).encode("utf-8")) == "x" * 500

