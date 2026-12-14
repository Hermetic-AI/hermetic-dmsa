"""复合分区键（``user#repo``）在治理读写接口上的端到端行为。

``/api/facets`` 给出的是库内分区键，而记忆层与 stdio MCP 载荷构造器分别接收
``user_id`` 与 ``repo``：治理接口必须先拆键再调用，响应回显调用方传入的
``scope`` 与 ``repo``，且任何接口都不得再回 ``user_id must not contain '#'``。
"""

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

USER = "demo"
REPO = "sub"
TARGET_REPO = "target"
PARTITION = f"{USER}#{REPO}"
TARGET_PARTITION = f"{USER}#{TARGET_REPO}"
SEPARATOR_ERROR = "must not contain"

_BODY = (
    "Bug: cache returns stale data\nRoot cause: revision is not incremented\n"
    "Fix: update revision in CacheStore\npytest: 3 passed"
)
_PROCEDURE = (
    "# Cache export\n1. open the store\n2. call export_cache\n"
    "Verification: pytest tests/test_cache.py"
)
_IMPORT_RECORD = {
    "scope": PARTITION,
    "request_id": "import-1",
    "session_id": "s-import",
    "content": "Bug: import path missing\nRoot cause: wrong module\npytest: 1 passed",
}
_IMPORT_JSONL = "\n".join([json.dumps(_IMPORT_RECORD), "not-json"])
_READ_CASES: list[tuple[str, dict[str, Any], Callable[[dict[str, Any]], bool]]] = [
    (
        "/api/governance/trust",
        {"scope": PARTITION},
        lambda body: body["scope"] == PARTITION and body["repo"] == "" and body["count"] >= 2,
    ),
    (
        "/api/governance/effectiveness",
        {"scope": PARTITION},
        lambda body: body["scope"] == PARTITION and body["samples"] == [],
    ),
    (
        "/api/conflicts",
        {"scope": PARTITION},
        lambda body: body["scope"] == PARTITION and len(body["conflicts"]) == 1,
    ),
    (
        "/api/procedures",
        {"scope": PARTITION},
        lambda body: body["procedures"][0]["title"] == "Cache export",
    ),
    (
        "/api/consolidations",
        {"scope": PARTITION},
        lambda body: len(body["consolidations"][0]["source_ids"]) == 2,
    ),
    (
        "/api/transfers",
        {"scope": TARGET_PARTITION},
        lambda body: body["transfers"][0]["target_scope"] == TARGET_PARTITION,
    ),
]
_WRITE_CASES: list[tuple[str, dict[str, Any], Callable[[dict[str, Any]], bool]]] = [
    (
        "/api/governance/forget",
        {"scope": PARTITION, "floor": 1.0, "min_age_days": 0},
        lambda body: body["scope"] == PARTITION and bool(body["evicted"]),
    ),
    (
        "/api/governance/restore",
        {"scope": PARTITION, "chunk_ids": ["missing"]},
        lambda body: body["scope"] == PARTITION and body["restored"] == 1,
    ),
    (
        "/api/procedures",
        {
            "scope": PARTITION,
            "request_id": "console-proc",
            "session_id": "s",
            "content": _PROCEDURE,
        },
        lambda body: body["stored"] and body["scope"] == PARTITION,
    ),
    (
        "/api/consolidate",
        {"scope": PARTITION, "min_group": 2},
        lambda body: body["scope"] == PARTITION and len(body["written"]) == 1,
    ),
    (
        "/api/transfer",
        {"scope": PARTITION, "source_repo": REPO, "target_repo": "moved"},
        lambda body: body["scope"] == PARTITION and body["target_scope"] == f"{USER}#moved",
    ),
    (
        "/api/memories",
        {
            "scope": PARTITION,
            "request_id": "console-1",
            "session_id": "s",
            "content": "Bug: retry loop never backs off\nRoot cause: fixed delay\npytest: 2 passed",
        },
        lambda body: body["stored"] and body["scope"] == PARTITION,
    ),
    (
        "/api/memories/import",
        {"jsonl": _IMPORT_JSONL},
        lambda body: (body["imported"], body["errors"]) == (1, 1),
    ),
    (
        "/api/reindex",
        {"scope": PARTITION},
        lambda body: body["scope"] == PARTITION and body["pending"] >= 1,
    ),
    (
        "/api/snapshot",
        {"scope": PARTITION, "root": "."},
        lambda body: body["scope"] == PARTITION and (body["files"], body["symbols"]) == (1, 1),
    ),
]


def _seed(path: Path, *, derived: bool = True) -> Path:
    """写入带冲突与流程的 ``demo#sub`` 分区；derived 为真时再生成合并与迁移记录。"""
    memory = CodingMemory(path)
    for request_id, session_id, author, moment in (
        ("req-a", "s1", "alice", 1_700_000_000),
        ("req-b", "s2", "bob", 1_700_010_000),
    ):
        memory.add_guarded(
            request_id,
            USER,
            session_id,
            [SourceMessage("assistant", _BODY, timestamp=moment)],
            repo=REPO,
            author=author,
        )
    memory.add_procedure("req-p", USER, "sp", [SourceMessage("assistant", _PROCEDURE)], repo=REPO)
    if derived:
        memory.consolidate(USER, REPO, min_group=2, limit=500)
        memory.transfer(USER, REPO, TARGET_REPO, limit=500)
    memory.close()
    return path


def _client(module: Any, tmp_path: Path, *, derived: bool = True, **overrides: Any) -> TestClient:
    """构造挂载单个治理模块的客户端。"""
    path = _seed(tmp_path / "memory.sqlite", derived=derived)
    (tmp_path / "sample.py").write_text("def run():\n    return 1\n", encoding="utf-8")
    return make_client_for(module, path, tmp_path, **overrides)


@pytest.mark.parametrize(("path", "params", "check"), _READ_CASES)
def test_read_endpoints_accept_partition_key(
    tmp_path: Path, path: str, params: dict[str, Any], check: Callable[[dict[str, Any]], bool]
) -> None:
    """只读治理接口按分区键返回各自的结构化载荷。"""
    response = _client(governance_read, tmp_path).get(path, params=params)

    assert response.status_code == 200
    assert check(response.json())


@pytest.mark.parametrize(("path", "body", "check"), _WRITE_CASES)
def test_write_endpoints_accept_partition_key(
    tmp_path: Path, path: str, body: dict[str, Any], check: Callable[[dict[str, Any]], bool]
) -> None:
    """写接口按分区键落到正确的分区，并回显调用方传入的 scope。"""
    client = _client(governance_write, tmp_path, derived=False, allow_writes=True)

    response = client.post(path, json=body)

    assert response.status_code == 200
    assert check(response.json())


@pytest.mark.parametrize("path", [case[0] for case in _READ_CASES])
def test_read_endpoints_never_report_separator_error(tmp_path: Path, path: str) -> None:
    """只读接口不得把分区键原样回传记忆层。"""
    params = next(case[1] for case in _READ_CASES if case[0] == path)

    response = _client(governance_read, tmp_path).get(path, params=params)

    assert SEPARATOR_ERROR not in response.text


@pytest.mark.parametrize("path", [case[0] for case in _WRITE_CASES])
def test_write_endpoints_never_report_separator_error(tmp_path: Path, path: str) -> None:
    """写接口不得把分区键原样回传记忆层。"""
    body = next(case[1] for case in _WRITE_CASES if case[0] == path)
    client = _client(governance_write, tmp_path, derived=False, allow_writes=True)

    response = client.post(path, json=body)

    assert SEPARATOR_ERROR not in response.text


def test_resolve_conflict_accepts_partition_key(tmp_path: Path) -> None:
    """仲裁按分区键定位冲突，并把结论写回信任计数。"""
    path = _seed(tmp_path / "memory.sqlite", derived=False)
    reader = make_client_for(governance_read, path, tmp_path)
    conflict = reader.get("/api/conflicts", params={"scope": PARTITION}).json()["conflicts"][0]
    client = make_client_for(governance_write, path, tmp_path, allow_writes=True)

    body = client.post(
        "/api/conflicts/resolve",
        json={"scope": PARTITION, "conflict_id": conflict["id"], "resolution": "keep_new"},
    ).json()

    assert body["scope"] == PARTITION
    assert body["applied"] is True
    assert body["conflict"]["status"] == "resolved"


def test_scope_delete_only_removes_target_partition(tmp_path: Path) -> None:
    """删除分区键只清理该仓库子域，同用户的其他子域原样保留。"""
    path = tmp_path / "memory.sqlite"
    memory = CodingMemory(path)
    try:
        memory.add(
            "req-sub",
            USER,
            "s-sub",
            [SourceMessage("assistant", _BODY, timestamp=1_700_000_000)],
            repo=REPO,
        )
        memory.add(
            "req-other",
            USER,
            "s-other",
            [
                SourceMessage(
                    "assistant", "Feature: export snapshot report", timestamp=1_710_000_000
                )
            ],
            repo="other",
        )
    finally:
        memory.close()
    client = make_client_for(governance_write, path, tmp_path, allow_writes=True)

    body = client.post("/api/scope/delete", json={"scope": PARTITION, "confirm": PARTITION}).json()

    assert body["scope"] == PARTITION
    assert body["deleted"] is True
    db = sqlite3.connect(path)
    try:
        remaining = {
            str(row[0]): int(row[1])
            for row in db.execute("SELECT user_id, COUNT(*) FROM chunks GROUP BY user_id")
        }
    finally:
        db.close()
    assert PARTITION not in remaining
    assert remaining.get(f"{USER}#other", 0) >= 1


def test_governance_rejects_scope_starting_with_separator(tmp_path: Path) -> None:
    """以分隔符开头的键没有 user_id，读写两侧都直接拒绝。"""
    reader = _client(governance_read, tmp_path)
    writer = _client(governance_write, tmp_path, derived=False, allow_writes=True)

    read = reader.get("/api/governance/trust", params={"scope": f"#{REPO}"})
    write = writer.post("/api/governance/forget", json={"scope": f"#{REPO}"})

    assert read.status_code == 400
    assert write.status_code == 400
    assert "must not start with" in read.json()["detail"]
    assert "must not start with" in write.json()["detail"]


def test_trust_report_honours_explicit_repo(tmp_path: Path) -> None:
    """显式给出的 repo 优先于分区键里的仓库子域。"""
    client = _client(governance_read, tmp_path)

    body = client.get(
        "/api/governance/trust", params={"scope": PARTITION, "repo": TARGET_REPO}
    ).json()

    assert body["scope"] == PARTITION
    assert body["repo"] == TARGET_REPO
