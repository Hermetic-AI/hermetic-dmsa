"""记忆切片列表与详情接口。"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.console_support import build_store, make_client


def test_list_memories_returns_paged_records(tmp_path: Path) -> None:
    """默认按时间倒序分页返回完整 provenance。"""
    client = make_client(build_store(tmp_path / "memory.sqlite"), tmp_path)

    body = client.get("/api/memories").json()

    assert body["total"] == 3
    assert body["page"] == 1
    assert body["page_size"] == 40
    assert body["records"][0]["request_id"] == "bug-request-2"
    assert body["records"][0]["kind"] == "bug_fix"
    assert body["records"][0]["root_cause"]


def test_list_memories_supports_combined_filters(tmp_path: Path) -> None:
    """scope、类型、经验槽位与符号条件可组合。"""
    client = make_client(build_store(tmp_path / "memory.sqlite"), tmp_path)

    body = client.get(
        "/api/memories",
        params={
            "scope": "repo-a",
            "kind": "bug_fix",
            "facet": "has_validation",
            "symbol": "CacheStore",
        },
    ).json()

    assert body["total"] == 1
    assert body["records"][0]["request_id"] == "bug-request"
    assert body["records"][0]["validation"] == "pytest: 3 passed"


def test_list_memories_can_export_all_rows(tmp_path: Path) -> None:
    """``all=1`` 返回全量记录，供前端导出。"""
    client = make_client(build_store(tmp_path / "memory.sqlite"), tmp_path)

    body = client.get("/api/memories", params={"all": "1"}).json()

    assert len(body["records"]) == 3


def test_list_memories_rejects_scan_overflow(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """超过扫描上限时返回可读错误，而不是静默截断。"""
    import dmsa.inspect.memory_browser_data as browser_data

    monkeypatch.setattr(browser_data, "MAX_SCAN_ROWS", 1)
    client = make_client(build_store(tmp_path / "memory.sqlite"), tmp_path)

    response = client.get("/api/memories", params={"kind": "bug_fix"})

    assert response.status_code == 400
    assert "scope" in response.json()["detail"]


def test_chunk_detail_returns_provenance_and_neighbors(tmp_path: Path) -> None:
    """详情包含来源消息、邻居切片与可选表字段。"""
    client = make_client(build_store(tmp_path / "memory.sqlite"), tmp_path)
    listed = client.get("/api/memories", params={"scope": "repo-b"}).json()
    chunk_id = listed["records"][0]["id"]

    body = client.get(f"/api/memories/{chunk_id}").json()

    assert body["id"] == chunk_id
    assert body["scope"] == "repo-b"
    assert body["source_content"].startswith("Feature:")
    assert body["neighbors"][0]["id"] == chunk_id
    assert body["lineage"] == []
    assert body["evidence_fields"] == []


def test_chunk_detail_rejects_unknown_id(tmp_path: Path) -> None:
    """未知切片 ID 返回 400。"""
    client = make_client(build_store(tmp_path / "memory.sqlite"), tmp_path)

    response = client.get("/api/memories/does-not-exist")

    assert response.status_code == 400
    assert "unknown chunk id" in response.json()["detail"]
