"""控制台检索接口：稀疏、召回解释、混合、时序回看与 RSI 检索。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from dmsa.console.api import search_advanced, search_basic
from dmsa.memory import CodingMemory, SourceMessage
from tests.console_support import build_store, make_client_for


def _client(module: Any, tmp_path: Path, **overrides: Any) -> TestClient:
    """构造只挂载单个检索模块的客户端。"""
    return make_client_for(module, build_store(tmp_path / "memory.sqlite"), tmp_path, **overrides)


def _solo_store(path: Path) -> Path:
    """写入只有一个作用域的记忆库。"""
    memory = CodingMemory(path)
    memory.add(
        "solo-1",
        "solo",
        "s1",
        [
            SourceMessage(
                "assistant",
                "Bug: cache returns stale data\nRoot cause: revision\nFix: bump\npytest: 1 passed",
                timestamp=1_700_000_000,
            )
        ],
    )
    memory.close()
    return path


def test_sparse_search_returns_scored_hits(tmp_path: Path) -> None:
    """稀疏检索返回带 ID、正文与分数的证据。"""
    client = _client(search_basic, tmp_path)

    body = client.post(
        "/api/search/sparse", json={"query": "cache stale", "scope": "repo-a", "top_k": 3}
    ).json()

    assert body["scope"] == "repo-a"
    assert body["hits"]
    assert set(body["hits"][0]) == {"id", "content", "score"}


def test_sparse_search_applies_policy_override(tmp_path: Path) -> None:
    """白名单内的策略覆盖生效。"""
    client = _client(search_basic, tmp_path)

    body = client.post(
        "/api/search/sparse",
        json={"query": "cache", "scope": "repo-a", "policy": {"sparse_weight": 2.0}},
    ).json()

    assert body["hits"]


def test_sparse_search_rejects_unknown_policy_field(tmp_path: Path) -> None:
    """白名单之外的策略字段返回 400。"""
    client = _client(search_basic, tmp_path)

    response = client.post(
        "/api/search/sparse",
        json={"query": "cache", "scope": "repo-a", "policy": {"chunk_size": 900}},
    )

    assert response.status_code == 400
    assert "unsupported policy field" in response.json()["detail"]


def test_sparse_search_rejects_out_of_range_top_k(tmp_path: Path) -> None:
    """top_k 必须落在 1 到 100。"""
    client = _client(search_basic, tmp_path)

    for top_k in (0, 101):
        response = client.post(
            "/api/search/sparse", json={"query": "cache", "scope": "repo-a", "top_k": top_k}
        )
        assert response.status_code == 422


def test_sparse_search_bounds_query_length(tmp_path: Path) -> None:
    """查询长度上限 2000，空查询被拒绝。"""
    client = _client(search_basic, tmp_path)

    blank = client.post("/api/search/sparse", json={"query": "", "scope": "repo-a"})
    assert blank.status_code == 422
    over = client.post("/api/search/sparse", json={"query": "x" * 2001, "scope": "repo-a"})
    assert over.status_code == 422
    edge = client.post("/api/search/sparse", json={"query": "x" * 2000, "scope": "repo-a"})
    assert edge.status_code == 200


def test_sparse_search_requires_scope_when_ambiguous(tmp_path: Path) -> None:
    """多作用域库必须显式给出 scope。"""
    client = _client(search_basic, tmp_path)

    response = client.post("/api/search/sparse", json={"query": "cache"})

    assert response.status_code == 400
    assert "scope is required" in response.json()["detail"]


def test_sparse_search_falls_back_to_single_scope(tmp_path: Path) -> None:
    """只有一个作用域时允许省略 scope。"""
    client = make_client_for(search_basic, _solo_store(tmp_path / "solo.sqlite"), tmp_path)

    body = client.post("/api/search/sparse", json={"query": "cache"}).json()

    assert body["scope"] == "solo"
    assert body["hits"]


def test_search_requires_token_when_configured(tmp_path: Path) -> None:
    """配置令牌后检索接口返回 401。"""
    client = _client(search_basic, tmp_path, token="s3cret")

    assert client.post("/api/search/sparse", json={"query": "cache"}).status_code == 401


def test_explain_returns_rounds_and_items(tmp_path: Path) -> None:
    """召回解释给出迭代轮次与每条证据的命中通道。"""
    client = _client(search_basic, tmp_path)

    body = client.post(
        "/api/search/explain", json={"query": "cache stale", "scope": "repo-a", "top_k": 3}
    ).json()

    assert body["query"] == "cache stale"
    assert body["hops"] == 1
    assert body["rounds"][0]["index"] == 0
    assert body["items"]
    assert set(body["items"][0]) >= {"id", "score", "channels", "matched_terms", "reason"}


def test_explain_supports_multi_hop(tmp_path: Path) -> None:
    """多跳检索按跳数记录轮次。"""
    client = _client(search_basic, tmp_path)

    body = client.post(
        "/api/search/explain", json={"query": "cache", "scope": "repo-a", "hops": 2}
    ).json()

    assert body["hops"] == 2
    assert len(body["rounds"]) >= 1


def test_explain_rejects_invalid_hops(tmp_path: Path) -> None:
    """跳数必须落在 1 到 3。"""
    client = _client(search_basic, tmp_path)

    for hops in (0, 4):
        response = client.post(
            "/api/search/explain", json={"query": "cache", "scope": "repo-a", "hops": hops}
        )
        assert response.status_code == 422


def test_hybrid_search_returns_fusion_details(tmp_path: Path) -> None:
    """混合检索给出通道贡献与重排增量。"""
    client = _client(search_advanced, tmp_path)

    body = client.post(
        "/api/search/hybrid", json={"query": "cache stale", "scope": "repo-a", "top_k": 3}
    ).json()

    assert body["dense_available"] is False
    assert body["items"]
    assert set(body["items"][0]) >= {"id", "fused", "channels", "contributions", "agreement"}


def test_hybrid_search_accepts_hybrid_policy_override(tmp_path: Path) -> None:
    """白名单内的融合参数覆盖生效。"""
    client = _client(search_advanced, tmp_path)

    response = client.post(
        "/api/search/hybrid",
        json={
            "query": "cache",
            "scope": "repo-a",
            "hybrid_policy": {"dense_weight": 0.0, "rerank_depth": 5},
        },
    )

    assert response.status_code == 200


def test_hybrid_search_rejects_unknown_hybrid_policy_field(tmp_path: Path) -> None:
    """白名单之外的融合参数字段返回 400。"""
    client = _client(search_advanced, tmp_path)

    response = client.post(
        "/api/search/hybrid",
        json={"query": "cache", "scope": "repo-a", "hybrid_policy": {"bogus": 1.0}},
    )

    assert response.status_code == 400
    assert "unsupported hybrid_policy field" in response.json()["detail"]


def test_as_of_search_returns_historical_hits(tmp_path: Path) -> None:
    """按写入序号回看历史证据，并回报当前写入序号。"""
    client = _client(search_advanced, tmp_path)

    body = client.post(
        "/api/search/as-of", json={"query": "cache", "scope": "repo-a", "as_of_revision": 1}
    ).json()

    assert body["as_of"] == {"revision": 1, "timestamp": None}
    assert body["scope_revision"] >= 1
    assert body["hits"]


def test_as_of_search_accepts_timestamp_coordinate(tmp_path: Path) -> None:
    """写入时刻坐标同样可用。"""
    client = _client(search_advanced, tmp_path)

    body = client.post(
        "/api/search/as-of",
        json={"query": "cache", "scope": "repo-a", "as_of_timestamp": 1_700_000_000},
    ).json()

    assert body["as_of"]["timestamp"] == 1_700_000_000


def test_as_of_search_requires_a_coordinate(tmp_path: Path) -> None:
    """两种坐标都缺失时返回 400。"""
    client = _client(search_advanced, tmp_path)

    response = client.post("/api/search/as-of", json={"query": "cache", "scope": "repo-a"})

    assert response.status_code == 400
    assert "as_of_revision or as_of_timestamp" in response.json()["detail"]


def test_rsi_search_returns_trace_id(tmp_path: Path) -> None:
    """RSI 检索返回可提交反馈的轨迹 ID。"""
    client = _client(search_advanced, tmp_path)

    body = client.post(
        "/api/search/rsi", json={"query": "cache stale", "scope": "repo-a", "top_k": 3}
    ).json()

    assert body["trace_id"]
    assert body["policy_version"]
    assert body["hits"]


def test_rsi_search_accepts_task_id_and_dense(tmp_path: Path) -> None:
    """任务标识与稠密开关可显式给出。"""
    client = _client(search_advanced, tmp_path)

    response = client.post(
        "/api/search/rsi",
        json={"query": "cache", "scope": "repo-a", "task_id": "task-1", "dense": True},
    )

    assert response.status_code == 200
    assert response.json()["trace_id"]


def test_rsi_search_rejects_unknown_field(tmp_path: Path) -> None:
    """RSI 检索不接受策略覆盖等未知字段。"""
    client = _client(search_advanced, tmp_path)

    response = client.post(
        "/api/search/rsi",
        json={"query": "cache", "scope": "repo-a", "policy": {"dense_weight": 1.0}},
    )

    assert response.status_code == 422
