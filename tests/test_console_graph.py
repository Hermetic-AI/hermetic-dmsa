"""控制台关系子图接口：节点、边、截断标记与计数。"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from fastapi.testclient import TestClient

from dmsa.console.api import graph
from dmsa.memory import CodingMemory, SourceMessage
from tests.console_support import build_store, make_client_for

_DIFF = (
    "diff --git a/src/cache.py b/src/cache.py\n"
    "--- a/src/cache.py\n"
    "+++ b/src/cache.py\n"
    "@@ -1,3 +1,6 @@\n"
    "+class CacheStore{index}:\n"
    "+    def export_cache_{index}(self):\n"
    "+        return {{}}\n"
    "tests/test_cache.py::test_export_{index}\n"
)


def _graph_store(path: Path, *, lineage: bool = True) -> Path:
    """写入带锚点、关系与血缘边的记忆库。"""
    memory = CodingMemory(path)
    for index in (1, 2):
        message = SourceMessage(
            "assistant", _DIFF.format(index=index), timestamp=1_700_000_000 + index
        )
        memory.add(f"req-{index}", "repo-a", f"s{index}", [message])
    memory.close()
    if not lineage:
        return path
    db = sqlite3.connect(path)
    try:
        ids = [str(row[0]) for row in db.execute("SELECT id FROM chunks ORDER BY rowid")]
        db.execute(
            "INSERT INTO memory_lineage VALUES(?,?,?,?,?)",
            ("repo-a", ids[1], ids[0], "supersedes", 1_700_000_100),
        )
        db.commit()
    finally:
        db.close()
    return path


def _client(tmp_path: Path, name: str = "graph.sqlite") -> TestClient:
    """构造挂载子图路由的客户端。"""
    return make_client_for(graph, _graph_store(tmp_path / name), tmp_path)


def _chunk_ids(path: Path) -> list[str]:
    """按写入顺序返回切片 ID。"""
    db = sqlite3.connect(path)
    try:
        return [str(row[0]) for row in db.execute("SELECT id FROM chunks ORDER BY rowid")]
    finally:
        db.close()


def test_graph_returns_nodes_and_edges(tmp_path: Path) -> None:
    """子图同时给出切片节点、锚点节点与带权边。"""
    client = _client(tmp_path)

    body = client.get("/api/graph", params={"scope": "repo-a"}).json()

    kinds = {node["kind"] for node in body["nodes"]}
    assert {"chunk", "file", "symbol", "test"} <= kinds
    assert set(body["nodes"][0]) == {"id", "kind", "label", "scope", "degree"}
    assert set(body["edges"][0]) == {"source", "target", "relation", "weight"}
    assert body["truncated"] is False
    assert body["counts"]["nodes"] == len(body["nodes"])
    assert body["counts"]["edges"] == len(body["edges"])
    assert body["counts"]["lineage"] == 1


def test_graph_expands_from_root_with_depth(tmp_path: Path) -> None:
    """从 root 出发时，更大的跳数会带入共享关系目标的相邻切片。"""
    path = _graph_store(tmp_path / "graph.sqlite", lineage=False)
    client = make_client_for(graph, path, tmp_path)
    root = _chunk_ids(path)[0]

    shallow = client.get("/api/graph", params={"scope": "repo-a", "root": root, "depth": 1}).json()
    deep = client.get("/api/graph", params={"scope": "repo-a", "root": root, "depth": 2}).json()

    assert shallow["counts"]["chunks"] == 1
    assert deep["counts"]["chunks"] == 2


def test_graph_rejects_unknown_root(tmp_path: Path) -> None:
    """未知起点切片返回 400。"""
    client = _client(tmp_path)

    response = client.get("/api/graph", params={"scope": "repo-a", "root": "missing"})

    assert response.status_code == 400
    assert "unknown root chunk id" in response.json()["detail"]


def test_graph_rejects_invalid_depth_and_limit(tmp_path: Path) -> None:
    """跳数与节点上限都必须落在允许区间。"""
    client = _client(tmp_path)

    for params in ({"depth": 0}, {"depth": 4}, {"limit": 0}, {"limit": 301}):
        response = client.get("/api/graph", params={"scope": "repo-a", **params})
        assert response.status_code == 400


def test_graph_marks_truncation(tmp_path: Path) -> None:
    """节点上限生效时如实标记截断。"""
    client = _client(tmp_path)

    body = client.get("/api/graph", params={"scope": "repo-a", "limit": 1}).json()

    assert body["truncated"] is True
    assert len(body["nodes"]) == 1


def test_graph_tolerates_database_without_anchors(tmp_path: Path) -> None:
    """没有锚点与关系的库只返回切片节点，边为空。"""
    client = make_client_for(graph, build_store(tmp_path / "plain.sqlite"), tmp_path)

    body = client.get("/api/graph", params={"scope": "repo-a"}).json()

    assert body["edges"] == []
    assert body["counts"]["targets"] == 0
    assert body["truncated"] is False


def test_graph_requires_token_when_configured(tmp_path: Path) -> None:
    """配置令牌后子图接口返回 401。"""
    client = make_client_for(
        graph, _graph_store(tmp_path / "graph.sqlite"), tmp_path, token="s3cret"
    )

    assert client.get("/api/graph", params={"scope": "repo-a"}).status_code == 401


def test_graph_accepts_partition_key(tmp_path: Path) -> None:
    """子图直接按分区键过滤 ``user_id`` 列，不需要拆键。"""
    path = tmp_path / "graph.sqlite"
    memory = CodingMemory(path)
    try:
        memory.add(
            "req-sub",
            "demo",
            "s-sub",
            [SourceMessage("assistant", _DIFF.format(index=1), timestamp=1_700_000_001)],
            repo="sub",
        )
    finally:
        memory.close()
    client = make_client_for(graph, path, tmp_path)

    body = client.get("/api/graph", params={"scope": "demo#sub"}).json()
    other = client.get("/api/graph", params={"scope": "demo#other"}).json()

    assert body["counts"]["chunks"] == 1
    assert {node["scope"] for node in body["nodes"]} == {"demo#sub"}
    assert other["counts"]["chunks"] == 0
    assert "must not contain" not in json.dumps(body)
