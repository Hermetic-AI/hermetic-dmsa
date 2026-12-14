"""ANN 与精确扫描同题对照基准的结构与判别力回归测试。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from benchmarks.coding.ann_vs_exact import DENSE_SCAN_MAX, _qdrant_client, run

pytest.importorskip("qdrant_client")
_client_warnings = pytest.importorskip("qdrant_client.common.client_warnings")


@pytest.fixture(scope="module")
def report() -> dict[str, Any]:
    result = run(sizes=(600,), paired_size=300, topics=6, lat_queries=8)
    # qdrant_client 的本地 payload index 告警是进程级只发一次; 这里消费后
    # 交还状态, 让 test_vector_index 的告警合同测试仍能观察到它。
    _client_warnings.SEEN_MESSAGES.discard("create-local-payload-indexes")
    return result


def test_report_structure_and_null_official_score(report: dict[str, Any]) -> None:
    assert report["official_score"] is None
    assert report["evaluation_type"] == "synthetic_proxy_not_official"
    assert report["support"] == "synthetic_mechanism_only"
    assert report["qdrant_backend"] == "local_file"
    assert report["dense_scan_limit_max"] == DENSE_SCAN_MAX == 100_000
    paired = report["paired"]
    assert paired["corpus_chunks"] == 300
    assert paired["queries"] == 6
    assert paired["gold_per_query"] == 2
    assert set(report["curves"]) == {"600"}


def test_paired_arms_agree_on_planted_gold(report: dict[str, Any]) -> None:
    """精确扫描必须命中全部植入金标, ANN 与其高度一致。"""
    paired = report["paired"]
    assert paired["exact_recall_at_k"] == 1.0
    assert paired["ann_recall_at_k"] >= 0.95
    assert paired["top_k_overlap_mean"] >= 0.9
    assert 0 <= paired["queries_with_different_top_k"] <= paired["queries"]


def test_curve_row_reports_p95_and_counts(report: dict[str, Any]) -> None:
    """曲线行给出双臂 P50/P95 与实际切片数。"""
    row = report["curves"]["600"]
    assert row["actual_chunks"] == row["target_chunks"] == 600
    assert row["exact"]["status"] == "ok"
    assert row["ann"]["status"] == "ok"
    for arm in ("exact", "ann"):
        assert row[arm]["p95_ms"] >= row[arm]["p50_ms"] >= 0
    assert row["exact_recall_at_k"] == 1.0
    assert row["ann_recall_at_k"] >= 0.95


def test_qdrant_client_url_branch_builds_server_client(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """传 url 走服务端模式且带加大超时; 不传仍走本地文件路径."""
    created: dict[str, Any] = {}

    class FakeClient:
        def __init__(self, **kwargs: Any) -> None:
            created.update(kwargs)

    monkeypatch.setattr("qdrant_client.QdrantClient", FakeClient)
    assert isinstance(_qdrant_client(Path("unused-dir"), "http://127.0.0.1:42817"), FakeClient)
    assert created == {"url": "http://127.0.0.1:42817", "timeout": 60}
    created.clear()
    assert isinstance(_qdrant_client(Path("unused-dir")), FakeClient)
    assert created == {"path": str(Path("unused-dir"))}
