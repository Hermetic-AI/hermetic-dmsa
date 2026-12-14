"""控制台治理接口：信任、有效性、冲突、流程、合并迁移的只读视图与写操作。"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from dmsa.console.api import governance_read, governance_write
from dmsa.memory import CodingMemory, SourceMessage
from tests.console_support import make_client_for

_BODY = (
    "Bug: cache returns stale data\nRoot cause: revision is not incremented\n"
    "Fix: update revision in CacheStore\npytest: 3 passed"
)
_PROCEDURE = (
    "# Cache export\n1. open the store\n2. call export_cache\n"
    "Verification: pytest tests/test_cache.py"
)
_IMPORT_RECORD = {
    "scope": "repo-a",
    "request_id": "import-1",
    "session_id": "s-import",
    "content": "Bug: import path missing\nRoot cause: wrong module\npytest: 1 passed",
}
_IMPORT_JSONL = "\n".join(
    [
        json.dumps(_IMPORT_RECORD),
        json.dumps({**_IMPORT_RECORD, "request_id": "import-2"}),
        "not-json",
    ]
)
_READ_CHECKS: list[tuple[str, dict[str, Any], Callable[[dict[str, Any]], bool]]] = [
    (
        "/api/governance/trust",
        {"scope": "repo-a"},
        lambda body: body["count"] == len(body["entries"]) >= 2,
    ),
    (
        "/api/governance/effectiveness",
        {"scope": "repo-a"},
        lambda body: body["label_recall"] is None and body["samples"] == [],
    ),
    (
        "/api/conflicts",
        {"scope": "repo-a"},
        lambda body: len(body["conflicts"]) == 1 and body["conflicts"][0]["status"] == "open",
    ),
    (
        "/api/procedures",
        {"scope": "repo-a"},
        lambda body: body["procedures"][0]["title"] == "Cache export",
    ),
    (
        "/api/consolidations",
        {"scope": "repo-a"},
        lambda body: len(body["consolidations"][0]["source_ids"]) == 2,
    ),
    (
        "/api/transfers",
        {"scope": "repo-a", "repo": "repo-b"},
        lambda body: body["transfers"][0]["target_scope"] == "repo-a#repo-b",
    ),
]
_HAPPY_CASES: list[tuple[str, dict[str, Any], Callable[[dict[str, Any]], bool]]] = [
    (
        "/api/governance/forget",
        {"scope": "repo-a", "floor": 1.0, "min_age_days": 0},
        lambda body: bool(body["evicted"]) and body["count"] >= 2,
    ),
    (
        "/api/governance/restore",
        {"scope": "repo-a", "chunk_ids": ["missing"]},
        lambda body: body["restored"] == 1,
    ),
    (
        "/api/procedures",
        {"scope": "repo-a", "request_id": "console-proc", "session_id": "s", "content": _PROCEDURE},
        lambda body: body["stored"] and len(body["procedure"]["steps"]) == 2,
    ),
    (
        "/api/consolidate",
        {"scope": "repo-a", "min_group": 2},
        lambda body: len(body["written"]) == 1,
    ),
    (
        "/api/transfer",
        {"scope": "repo-a", "source_repo": "", "target_repo": "repo-c"},
        lambda body: body["target_scope"] == "repo-a#repo-c" and bool(body["transferred"]),
    ),
    (
        "/api/memories",
        {
            "scope": "repo-a",
            "request_id": "console-1",
            "session_id": "s",
            "content": "Bug: retry loop never backs off\nRoot cause: fixed delay\npytest: 2 passed",
        },
        lambda body: body["stored"] and body["admission"]["reason"] == "novel",
    ),
    (
        "/api/memories/import",
        {"jsonl": _IMPORT_JSONL},
        lambda body: (body["imported"], body["skipped"], body["errors"]) == (1, 1, 1),
    ),
    (
        "/api/scope/delete",
        {"scope": "repo-a", "confirm": "repo-a"},
        lambda body: body["deleted"] is True,
    ),
    ("/api/reindex", {"scope": "repo-a"}, lambda body: body["pending"] >= 1),
    (
        "/api/snapshot",
        {"scope": "repo-a", "root": "."},
        lambda body: (body["root"], body["files"], body["symbols"]) == (".", 1, 1),
    ),
]
_INVALID_CASES: list[tuple[str, dict[str, Any], int]] = [
    ("/api/governance/forget", {"scope": "repo-a", "floor": 2.0}, 422),
    ("/api/governance/restore", {"scope": "repo-a", "chunk_ids": []}, 422),
    ("/api/conflicts/resolve", {"scope": "repo-a", "conflict_id": "x", "resolution": "no"}, 400),
    ("/api/procedures", {"scope": "repo-a", "request_id": "r", "session_id": "s"}, 422),
    ("/api/consolidate", {"scope": "repo-a", "min_group": 1}, 422),
    ("/api/transfer", {"scope": "repo-a", "target_repo": ""}, 422),
    ("/api/memories", {"scope": "repo-a", "request_id": "r"}, 422),
    ("/api/memories/import", {}, 400),
    ("/api/scope/delete", {"scope": "repo-a", "confirm": "other"}, 400),
    ("/api/reindex", {"scope": "repo-a", "embed_batch": 0}, 422),
    ("/api/snapshot", {"scope": "repo-a", "root": "../outside"}, 400),
]


def _seed(path: Path, *, derived: bool = True) -> Path:
    """写入带冲突与流程的记忆库；derived 为真时再生成合并与迁移记录。"""
    memory = CodingMemory(path)
    for request_id, session_id, author, moment in (
        ("req-a", "s1", "alice", 1_700_000_000),
        ("req-b", "s2", "bob", 1_700_010_000),
    ):
        memory.add_guarded(
            request_id,
            "repo-a",
            session_id,
            [SourceMessage("assistant", _BODY, timestamp=moment)],
            author=author,
        )
    memory.add_procedure("req-p", "repo-a", "sp", [SourceMessage("assistant", _PROCEDURE)])
    if derived:
        memory.consolidate("repo-a", "", min_group=2, limit=500)
        memory.transfer("repo-a", "", "repo-b", limit=500)
    memory.close()
    return path


def _client(module: Any, tmp_path: Path, *, derived: bool = True, **overrides: Any) -> TestClient:
    """构造挂载单个治理模块的客户端。"""
    path = _seed(tmp_path / "memory.sqlite", derived=derived)
    (tmp_path / "sample.py").write_text("def run():\n    return 1\n", encoding="utf-8")
    return make_client_for(module, path, tmp_path, **overrides)


@pytest.mark.parametrize(("path", "params", "check"), _READ_CHECKS)
def test_read_endpoints_return_payload(
    tmp_path: Path, path: str, params: dict[str, Any], check: Callable[[dict[str, Any]], bool]
) -> None:
    """只读治理接口返回各自的结构化载荷。"""
    response = _client(governance_read, tmp_path).get(path, params=params)

    assert response.status_code == 200
    assert check(response.json())


@pytest.mark.parametrize("path", [case[0] for case in _READ_CHECKS])
def test_read_endpoints_require_scope(tmp_path: Path, path: str) -> None:
    """只读治理接口必须显式给出 scope。"""
    assert _client(governance_read, tmp_path).get(path).status_code == 422


def test_conflicts_rejects_unknown_status(tmp_path: Path) -> None:
    """未登记的状态过滤返回 400。"""
    client = _client(governance_read, tmp_path)

    response = client.get("/api/conflicts", params={"scope": "repo-a", "status": "bogus"})

    assert response.status_code == 400


def test_read_endpoints_tolerate_missing_tables(tmp_path: Path) -> None:
    """旧库缺可选表时返回空列表，而不是 500。"""
    path = _seed(tmp_path / "memory.sqlite")
    db = sqlite3.connect(path)
    try:
        for table in ("procedures", "write_conflicts", "memory_consolidations", "memory_transfers"):
            db.execute(f"DROP TABLE {table}")
        db.commit()
    finally:
        db.close()
    client = make_client_for(governance_read, path, tmp_path)

    assert client.get("/api/procedures", params={"scope": "repo-a"}).json()["procedures"] == []
    assert client.get("/api/conflicts", params={"scope": "repo-a"}).json()["conflicts"] == []
    merged = client.get("/api/consolidations", params={"scope": "repo-a"}).json()
    assert merged["consolidations"] == []
    assert client.get("/api/transfers", params={"scope": "repo-a"}).json()["transfers"] == []


@pytest.mark.parametrize(("path", "body", "check"), _HAPPY_CASES)
def test_write_endpoints_return_payload(
    tmp_path: Path, path: str, body: dict[str, Any], check: Callable[[dict[str, Any]], bool]
) -> None:
    """写接口在开启能力后返回各自的结果载荷。"""
    client = _client(governance_write, tmp_path, derived=False, allow_writes=True)

    response = client.post(path, json=body)

    assert response.status_code == 200
    assert check(response.json())


@pytest.mark.parametrize(("path", "body"), [(case[0], case[1]) for case in _HAPPY_CASES])
def test_write_endpoints_require_allow_writes(
    tmp_path: Path, path: str, body: dict[str, Any]
) -> None:
    """未开启写能力时全部写接口返回 403。"""
    client = _client(governance_write, tmp_path, derived=False)

    response = client.post(path, json=body)

    assert response.status_code == 403
    assert "writes" in response.json()["detail"]


@pytest.mark.parametrize(("path", "body", "status"), _INVALID_CASES)
def test_write_endpoints_reject_invalid_payload(
    tmp_path: Path, path: str, body: dict[str, Any], status: int
) -> None:
    """非法入参按 400 或 422 拒绝。"""
    client = _client(governance_write, tmp_path, derived=False, allow_writes=True)

    assert client.post(path, json=body).status_code == status


def test_resolve_conflict_applies_resolution(tmp_path: Path) -> None:
    """仲裁结论写回冲突状态与双方条目的信任计数。"""
    path = _seed(tmp_path / "memory.sqlite", derived=False)
    reader = make_client_for(governance_read, path, tmp_path)
    conflict = reader.get("/api/conflicts", params={"scope": "repo-a"}).json()["conflicts"][0]
    client = make_client_for(governance_write, path, tmp_path, allow_writes=True)

    body = client.post(
        "/api/conflicts/resolve",
        json={"scope": "repo-a", "conflict_id": conflict["id"], "resolution": "keep_new"},
    ).json()

    assert body["applied"] is True
    assert body["conflict"]["status"] == "resolved"
    assert body["confirmed"]


def test_forget_then_restore_round_trip(tmp_path: Path) -> None:
    """遗忘淘汰后再恢复，被淘汰的条目重新参与检索。"""
    client = _client(governance_write, tmp_path, derived=False, allow_writes=True)
    evicted = client.post(
        "/api/governance/forget", json={"scope": "repo-a", "floor": 1.0, "min_age_days": 0}
    ).json()["evicted"]

    body = client.post(
        "/api/governance/restore", json={"scope": "repo-a", "chunk_ids": evicted}
    ).json()

    assert body["restored"] == len(evicted)


def test_import_memories_rejects_oversized_batch(tmp_path: Path) -> None:
    """单次导入超过 500 条直接拒绝。"""
    client = _client(governance_write, tmp_path, derived=False, allow_writes=True)
    line = json.dumps({**_IMPORT_RECORD, "request_id": "x"})

    response = client.post("/api/memories/import", json={"jsonl": "\n".join([line] * 501)})

    assert response.status_code == 400
    assert "limited to 500 records" in response.json()["detail"]
