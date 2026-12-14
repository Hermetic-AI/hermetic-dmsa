"""概览、时间线、facets 与能力开关接口。"""

from __future__ import annotations

from pathlib import Path

from tests.console_support import build_store, make_client


def test_overview_reports_counts_and_optional_tables(tmp_path: Path) -> None:
    """概览包含基础计数、可选表行数与向量覆盖率。"""
    client = make_client(build_store(tmp_path / "memory.sqlite"), tmp_path)

    body = client.get("/api/overview").json()

    assert body["counts"] == {
        "requests": 3,
        "messages": 3,
        "chunks": 3,
        "vectors": 0,
        "scopes": 2,
    }
    assert body["tables"]["memory_stats"] == 3
    assert body["tables"]["code_anchors"] >= 0
    # RSI 审计表在首次反馈前不存在，因此不出现在可选表计数里。
    assert "rsi_events" not in body["tables"]
    assert body["vector_coverage"]["ratio"] == 0.0
    assert body["corpus"]["scopes_with_revision"] == 2
    assert body["read_only"] is True


def test_overview_lists_scopes_without_vectors(tmp_path: Path) -> None:
    """无向量时按 scope 报告缺口，供重索引入口使用。"""
    client = make_client(build_store(tmp_path / "memory.sqlite"), tmp_path)

    coverage = client.get("/api/overview").json()["vector_coverage"]

    assert coverage["scopes_without_vectors"] == [
        {"scope": "repo-a", "chunks": 2},
        {"scope": "repo-b", "chunks": 1},
    ]


def test_timeline_buckets_by_day_and_week(tmp_path: Path) -> None:
    """时间线按天与按周聚合并保持稳定排序。"""
    client = make_client(build_store(tmp_path / "memory.sqlite"), tmp_path)

    days = client.get("/api/timeline", params={"bucket": "day"}).json()
    weeks = client.get("/api/timeline", params={"bucket": "week"}).json()

    assert [point["bucket"] for point in days["points"]] == [
        "2023-11-14",
        "2024-03-09",
        "2024-07-03",
    ]
    assert days["points"][0]["chunks"] == 1
    assert all(point["chunks"] >= 1 for point in weeks["points"])
    assert len(weeks["points"]) <= len(days["points"])


def test_timeline_can_be_scoped(tmp_path: Path) -> None:
    """按 scope 过滤后只剩该 scope 的切片。"""
    client = make_client(build_store(tmp_path / "memory.sqlite"), tmp_path)

    body = client.get("/api/timeline", params={"bucket": "day", "scope": "repo-b"}).json()

    assert [point["bucket"] for point in body["points"]] == ["2024-03-09"]


def test_timeline_rejects_unknown_bucket(tmp_path: Path) -> None:
    """未知聚合粒度返回 400。"""
    client = make_client(build_store(tmp_path / "memory.sqlite"), tmp_path)

    response = client.get("/api/timeline", params={"bucket": "hour"})

    assert response.status_code == 400
    assert "bucket" in response.json()["detail"]


def test_facets_expose_filter_candidates(tmp_path: Path) -> None:
    """facets 返回 scope、角色、结果与符号候选，并附带计数。"""
    client = make_client(build_store(tmp_path / "memory.sqlite"), tmp_path)

    body = client.get("/api/facets").json()

    assert body["scopes"] == ["repo-a", "repo-b"]
    assert set(body["roles"]) == {"assistant", "tool", "user"}
    assert body["scope_counts"] == [
        {"name": "repo-a", "count": 2},
        {"name": "repo-b", "count": 1},
    ]
    assert {"name": "assistant", "count": 1} in body["role_counts"]
    assert "CacheStore" in body["symbols"]
    assert "src/cache.py" in body["paths"]


def test_capabilities_endpoint_matches_settings(tmp_path: Path) -> None:
    """能力开关接口与启动参数一致。"""
    client = make_client(build_store(tmp_path / "memory.sqlite"), tmp_path, allow_writes=True)

    assert client.get("/api/capabilities").json() == {
        "writes": True,
        "jobs": False,
        "models": False,
        "token_required": False,
    }
