"""评测详情与行分页接口：矩阵摘要、筛选、分页边界与非法参数。"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.test_console_eval import _Clients, _Job, _write_large, clients

__all__ = ["clients"]


def test_detail_returns_matrices_without_rows(clients: _Clients) -> None:
    """详情返回聚合矩阵与每档行数，绝不内联逐任务行。"""
    body = clients["detail"].get("/api/eval/runs/coding-mini").json()
    assert body["summary"]["kind"] == "coding"
    assert body["metrics_by_arm_and_noise"]["no_memory"]["low"]["evidence_recall"] == 0.0
    assert body["metrics_by_task_kind"]["bug"]["task_count"] == 4
    assert body["noise_degradation_low_to_high"]["sparse"] == 0.5
    assert body["noise_levels"] == {"low": 4, "high": 4}
    assert body["metrics_detail"]["ndcg"] == 0.4
    assert "rows" not in body


@pytest.mark.parametrize(
    "path", ["/api/eval/runs/missing", "/api/eval/runs/missing/rows", "/api/eval/runs/sub\\dir"]
)
def test_detail_and_rows_reject_unknown_ids(clients: _Clients, path: str) -> None:
    """未知或带路径分隔符的 run id 在详情与行分页上都返回 400。"""
    assert clients["detail"].get(path).status_code == 400


def test_rows_pages_server_side_on_large_artifact(clients: _Clients, tmp_path: Path) -> None:
    """超过 1 MB 的产物也只返回当前页，响应体保持很小。"""
    _write_large(tmp_path)
    response = clients["detail"].get("/api/eval/runs/large/rows", params={"page": 2})
    body = response.json()
    assert body["total"] == 3000
    assert body["pages"] == 75
    assert len(body["items"]) == 40
    assert body["items"][0]["task_id"] == "task-00040"
    assert len(response.content) < 100_000


@pytest.mark.parametrize(
    ("run_id", "params", "total"),
    [
        ("coding-mini", {"arm": "sparse", "kind": "feature", "noise": "low"}, 2),
        ("vertical-smoke", {"question_type": "multi"}, 1),
        ("vertical-smoke", {"arm": "sparse"}, 3),
        ("coding-mini", {"page": 99}, 8),
    ],
)
def test_rows_filters_and_page_bounds(
    clients: _Clients, run_id: str, params: _Job, total: int
) -> None:
    """coding 与 vertical 产物都支持组合筛选；超出末页保留总数。"""
    body = clients["detail"].get(f"/api/eval/runs/{run_id}/rows", params=params).json()
    assert body["total"] == total
    assert body["filters"]["noise"] == params.get("noise", "")


@pytest.mark.parametrize(
    "params", [{"page": 0}, {"page_size": 0}, {"page_size": 201}, {"page": "abc"}]
)
def test_rows_rejects_invalid_pagination(clients: _Clients, params: _Job) -> None:
    """非法分页参数返回 400。"""
    response = clients["detail"].get("/api/eval/runs/coding-mini/rows", params=params)
    assert response.status_code == 400
