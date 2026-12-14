"""复合分区键（``user#repo``）在检索接口上的端到端行为。

``/api/facets`` 给出的是库内分区键，而记忆层分别接收 ``user_id`` 与 ``repo``：
检索接口必须先拆键再调用，否则会触发 ``user_id must not contain '#'``。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from dmsa.console.api import search_advanced, search_basic
from dmsa.memory import CodingMemory, SourceMessage
from tests.console_support import make_client_for

USER = "demo"
REPO = "sub"
OTHER_REPO = "other"
PARTITION = f"{USER}#{REPO}"
OTHER_PARTITION = f"{USER}#{OTHER_REPO}"
SEPARATOR_ERROR = "must not contain"

_SUB_BODY = (
    "Bug: cache returns stale data in src/cache.py\n"
    "Root cause: revision is not incremented\n"
    "Fix: update revision in CacheStore"
)
_OTHER_BODY = (
    "Feature: export snapshot report\nImplementation: add export_snapshot in src/report.py"
)


def seed_partitions(path: Path) -> Path:
    """写入同一用户的两个仓库子域，便于验证分区隔离。"""
    memory = CodingMemory(path)
    try:
        memory.add(
            "req-sub",
            USER,
            "s-sub",
            [SourceMessage("assistant", _SUB_BODY, timestamp=1_700_000_000)],
            repo=REPO,
        )
        memory.add(
            "req-other",
            USER,
            "s-other",
            [SourceMessage("assistant", _OTHER_BODY, timestamp=1_710_000_000)],
            repo=OTHER_REPO,
        )
    finally:
        memory.close()
    return path


def _client(module: Any, tmp_path: Path) -> TestClient:
    """构造只挂载单个检索模块的客户端。"""
    return make_client_for(module, seed_partitions(tmp_path / "memory.sqlite"), tmp_path)


def _joined(body: dict[str, Any]) -> str:
    """把命中正文拼成一段文本，便于断言分区隔离。"""
    return " ".join(str(hit.get("content", "")) for hit in body["hits"])


def test_sparse_search_accepts_partition_key(tmp_path: Path) -> None:
    """分区键拆成 user_id 与仓库子域后检索成功。"""
    client = _client(search_basic, tmp_path)

    body = client.post(
        "/api/search/sparse", json={"query": "cache stale revision", "scope": PARTITION}
    ).json()

    assert body["scope"] == USER
    assert body["repo"] == REPO
    assert body["hits"]
    assert "revision" in _joined(body)


def test_sparse_search_partition_key_isolates_repository(tmp_path: Path) -> None:
    """同一用户的另一个仓库子域不会串证据。"""
    client = _client(search_basic, tmp_path)

    body = client.post(
        "/api/search/sparse", json={"query": "export snapshot report", "scope": OTHER_PARTITION}
    ).json()

    assert body["repo"] == OTHER_REPO
    assert "export_snapshot" in _joined(body)
    assert "CacheStore" not in _joined(body)


def test_sparse_search_explicit_repo_overrides_partition_key(tmp_path: Path) -> None:
    """显式给出的 repo 优先于分区键里的仓库子域。"""
    client = _client(search_basic, tmp_path)

    body = client.post(
        "/api/search/sparse",
        json={"query": "export snapshot report", "scope": PARTITION, "repo": OTHER_REPO},
    ).json()

    assert body["scope"] == USER
    assert body["repo"] == OTHER_REPO
    assert "export_snapshot" in _joined(body)


def test_sparse_search_rejects_scope_starting_with_separator(tmp_path: Path) -> None:
    """以分隔符开头的键没有 user_id，直接拒绝而不是回落到全库。"""
    client = _client(search_basic, tmp_path)

    response = client.post("/api/search/sparse", json={"query": "cache", "scope": f"#{REPO}"})

    assert response.status_code == 400
    assert "must not start with" in response.json()["detail"]


def test_sparse_search_still_requires_scope_when_ambiguous(tmp_path: Path) -> None:
    """多作用域库省略 scope 时仍然报错。"""
    client = _client(search_basic, tmp_path)

    response = client.post("/api/search/sparse", json={"query": "cache"})

    assert response.status_code == 400
    assert "scope is required" in response.json()["detail"]


def test_explain_accepts_partition_key(tmp_path: Path) -> None:
    """召回解释同样按拆开后的两个维度检索。"""
    client = _client(search_basic, tmp_path)

    body = client.post(
        "/api/search/explain", json={"query": "cache stale", "scope": PARTITION, "hops": 2}
    ).json()

    assert body["scope"] == USER
    assert body["repo"] == REPO
    assert body["rounds"]
    assert body["items"]


def test_hybrid_accepts_partition_key(tmp_path: Path) -> None:
    """混合检索接受分区键。"""
    client = _client(search_advanced, tmp_path)

    body = client.post(
        "/api/search/hybrid", json={"query": "cache stale", "scope": PARTITION}
    ).json()

    assert body["scope"] == USER
    assert body["repo"] == REPO
    assert body["items"]


def test_as_of_accepts_partition_key(tmp_path: Path) -> None:
    """时序回看接受分区键。"""
    client = _client(search_advanced, tmp_path)

    body = client.post(
        "/api/search/as-of",
        json={"query": "cache", "scope": PARTITION, "as_of_revision": 1},
    ).json()

    assert body["scope"] == USER
    assert body["repo"] == REPO
    assert body["hits"]


def test_rsi_search_accepts_partition_key(tmp_path: Path) -> None:
    """RSI 检索接受分区键，并留下可反馈的轨迹。"""
    client = _client(search_advanced, tmp_path)

    body = client.post("/api/search/rsi", json={"query": "cache stale", "scope": PARTITION}).json()

    assert body["scope"] == USER
    assert body["repo"] == REPO
    assert body["trace_id"]
    assert body["policy_version"]


@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("/api/search/sparse", {"query": "cache"}),
        ("/api/search/explain", {"query": "cache"}),
        ("/api/search/hybrid", {"query": "cache"}),
        ("/api/search/as-of", {"query": "cache", "as_of_revision": 1}),
        ("/api/search/rsi", {"query": "cache"}),
    ],
)
def test_search_never_reports_separator_validation_error(
    tmp_path: Path, path: str, body: dict[str, Any]
) -> None:
    """任何检索模式都不得把分区键原样回传记忆层。"""
    basic_paths = {"/api/search/sparse", "/api/search/explain"}
    module = search_basic if path in basic_paths else search_advanced
    client = _client(module, tmp_path)

    response = client.post(path, json={**body, "scope": PARTITION})

    assert response.status_code == 200
    assert SEPARATOR_ERROR not in response.text
