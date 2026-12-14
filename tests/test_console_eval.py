"""评测 API：只读路由的索引、榜单、对比与凭证契约。"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from dmsa.console.api import eval_compare, eval_detail, eval_jobs
from dmsa.console.api import eval_index as eval_index_api
from dmsa.console.serializers import OFFICIAL_BADGE
from tests.console_support import build_store, make_client_for

_Clients = dict[str, TestClient]
_Job = dict[str, Any]
_BASE_MTIME = 1_700_000_000


def _coding(recall: float = 0.5) -> dict[str, Any]:
    """构造 coding 形状产物；官方分数故意非空，验证响应必须覆盖。"""
    rows = [
        {
            "task_id": f"t{i}",
            "arm": "no_memory" if i % 2 else "sparse",
            "kind": "bug" if i % 2 else "feature",
        }
        for i in range(8)
    ]
    return {
        "evaluation_type": "synthetic_proxy_not_official",
        "official_score": 0.99,
        "run_metadata": {"git_commit": "abc123", "arms": ["no_memory", "sparse"]},
        "metrics": {"evidence_recall": recall, "ndcg": 0.4},
        "metrics_by_arm_and_noise": {"no_memory": {"low": {"evidence_recall": 0.0}}},
        "metrics_by_task_kind": {"bug": {"task_count": 4}},
        "noise_degradation_low_to_high": {"no_memory": 0.0, "sparse": 0.5},
        "noise_levels": {"low": rows[:4], "high": rows[4:]},
    }


def _vertical() -> dict[str, Any]:
    """构造 vertical 形状产物。"""
    overall = {"sparse": {"task_count": 3, "recall_any@10": 0.7, "mean_search_ms": 12.5}}
    rows = [
        {
            "question_id": f"q{i}",
            "arms": {"sparse": {"first_gold_rank": i + 1}},
            "question_type": "single" if i < 2 else "multi",
        }
        for i in range(3)
    ]
    return {
        "evaluation_type": "longmemeval_retrieval_local",
        "run_metadata": {"dataset": "longmemeval_s_cleaned", "git_commit": "def456"},
        "metrics": {"overall": overall, "by_question_type": {"single": overall}},
        "rows": rows,
    }


def _seed(root: Path) -> None:
    """把合成产物与假 benchmarks 包写进临时仓库根。"""
    results = root / "benchmarks" / "results"
    fixtures = root / "benchmarks" / "coding" / "fixtures"
    results.mkdir(parents=True, exist_ok=True)
    fixtures.mkdir(parents=True, exist_ok=True)
    (root / "benchmarks" / "__init__.py").write_text("", encoding="utf-8")
    (fixtures / "mini.json").write_text("{}", encoding="utf-8")
    payloads = (
        ("coding-mini", _coding()),
        ("coding-mini-2", _coding(0.75)),
        ("vertical-smoke", _vertical()),
    )
    for offset, (name, payload) in enumerate(payloads):
        path = results / f"{name}.json"
        path.write_text(json.dumps(payload), encoding="utf-8")
        os.utime(path, (_BASE_MTIME + offset, _BASE_MTIME + offset))
    (results / "coding-mini.plan.json").write_text("{}", encoding="utf-8")


def _write_large(root: Path, rows: int = 3000) -> None:
    """写入超过 1 MB 的合成 coding 产物，用于验证服务端分页。"""
    payload = _coding()
    payload["noise_levels"] = {
        "low": [
            {
                "task_id": f"task-{i:05d}",
                "arm": "no_memory",
                "evidence_ids": ["evidence-identifier-padding-0000"] * 8,
            }
            for i in range(rows)
        ]
    }
    path = root / "benchmarks" / "results" / "large.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    assert path.stat().st_size > 1_000_000


@pytest.fixture
def clients(tmp_path: Path) -> _Clients:
    """为四个评测路由模块各挂一个 TestClient。"""
    _seed(tmp_path)
    store = build_store(tmp_path / "memory.sqlite")
    modules = {
        "index": eval_index_api,
        "detail": eval_detail,
        "compare": eval_compare,
        "jobs": eval_jobs,
    }
    return {
        name: make_client_for(module, store, tmp_path, allow_jobs=name == "jobs")
        for name, module in modules.items()
    }


@pytest.mark.parametrize(
    ("client", "path", "params", "key"),
    [
        ("index", "/api/eval/runs", {}, "runs"),
        ("index", "/api/eval/leaderboard", {"metric": "evidence_recall"}, "rows"),
        ("detail", "/api/eval/runs/coding-mini", {}, "summary"),
        ("detail", "/api/eval/runs/coding-mini/rows", {}, "items"),
        ("compare", "/api/eval/compare", {"ids": "coding-mini,coding-mini-2"}, "deltas"),
        ("jobs", "/api/eval/templates", {}, "templates"),
        ("jobs", "/api/eval/jobs", {}, "jobs"),
    ],
)
def test_read_endpoints_return_honest_payloads(
    clients: _Clients, client: str, path: str, params: _Job, key: str
) -> None:
    """每个只读接口都返回关键字段，并强制 official_score 为空与口径徽章。"""
    response = clients[client].get(path, params=params)
    body = response.json()
    assert response.status_code == 200
    assert key in body
    assert body["official_score"] is None
    assert body["badge"] == OFFICIAL_BADGE


def test_runs_lists_summaries_newest_first(clients: _Clients, tmp_path: Path) -> None:
    """运行列表按修改时间倒序返回摘要，并跳过计划文件与非评测 JSON。"""
    (tmp_path / "benchmarks" / "results" / "notes.json").write_text('{"a": 1}', encoding="utf-8")
    body = clients["index"].get("/api/eval/runs").json()
    assert [run["run_id"] for run in body["runs"]] == [
        "vertical-smoke",
        "coding-mini-2",
        "coding-mini",
    ]


@pytest.mark.parametrize(
    ("params", "count"),
    [
        ({"kind": "vertical"}, 1),
        ({"evaluation_type": "synthetic_proxy_not_official"}, 2),
        ({"q": "LONGMEMEVAL"}, 1),
        ({"kind": "nope"}, 0),
    ],
)
def test_runs_filters_by_kind_type_and_keyword(clients: _Clients, params: _Job, count: int) -> None:
    """类型与关键字筛选可组合使用；未知类型返回空列表。"""
    body = clients["index"].get("/api/eval/runs", params=params).json()
    assert body["count"] == count


@pytest.mark.parametrize(
    ("params", "expected"),
    [
        ({"metric": "evidence_recall"}, ["coding-mini-2", "coding-mini"]),
        (
            {"metric": "sparse.recall_any@10", "evaluation_type": "longmemeval_retrieval_local"},
            ["vertical-smoke"],
        ),
        ({"metric": "sparse.mean_search_ms"}, ["vertical-smoke"]),
    ],
)
def test_leaderboard_sorts_and_filters(
    clients: _Clients, params: _Job, expected: list[str]
) -> None:
    """榜单按指标排序、按评测类型筛选，并给出排名与未排名清单。"""
    body = clients["index"].get("/api/eval/leaderboard", params=params).json()
    assert [row["run_id"] for row in body["rows"]] == expected
    assert [row["rank"] for row in body["rows"]] == list(range(1, len(expected) + 1))
    assert body["metric"] == params["metric"]
    assert body["higher_is_better"] is not params["metric"].endswith("ms")
    assert body["ranked"] == len(expected)
    assert body["total"] == body["ranked"] + len(body["unranked"])


def test_leaderboard_rejects_unknown_metric(clients: _Clients) -> None:
    """未知指标返回 400，而不是静默的空榜单。"""
    response = clients["index"].get("/api/eval/leaderboard", params={"metric": "nope"})
    assert response.status_code == 400
    assert "unknown leaderboard metric" in response.json()["detail"]


def test_leaderboard_reports_metrics_and_types(clients: _Clients) -> None:
    """榜单给出指标并集、覆盖次数与全部评测类型。"""
    body = clients["index"].get("/api/eval/leaderboard").json()
    catalog = {item["key"]: item for item in body["metrics"]}
    assert catalog["evidence_recall"]["count"] == 2
    assert catalog["evidence_recall"]["higher_is_better"] is True
    assert catalog["sparse.mean_search_ms"]["higher_is_better"] is False
    assert set(body["evaluation_types"]) == {
        "synthetic_proxy_not_official",
        "longmemeval_retrieval_local",
    }
    assert body["official_score"] is None
    assert body["badge"] == OFFICIAL_BADGE


def test_compare_reports_deltas_against_baseline(clients: _Clients) -> None:
    """对比以第一个 run 为基线计算差分。"""
    body = (
        clients["compare"]
        .get("/api/eval/compare", params={"ids": "coding-mini,coding-mini-2"})
        .json()
    )
    assert body["baseline"] == "coding-mini"
    assert body["deltas"]["evidence_recall"]["coding-mini-2"] == 0.25


@pytest.mark.parametrize(
    "ids",
    [
        "",
        "coding-mini",
        "coding-mini, coding-mini",
        "coding-mini,missing",
        ",".join(f"run-{index}" for index in range(9)),
    ],
)
def test_compare_rejects_invalid_id_lists(clients: _Clients, ids: str) -> None:
    """少于两个、重复、未知或超过上限的 id 列表都返回 400。"""
    response = clients["compare"].get("/api/eval/compare", params={"ids": ids})
    assert response.status_code == 400


@pytest.mark.parametrize(
    ("module", "path"),
    [
        (eval_index_api, "/api/eval/runs"),
        (eval_detail, "/api/eval/runs/coding-mini"),
        (eval_jobs, "/api/eval/templates"),
    ],
)
def test_read_endpoints_require_token(tmp_path: Path, module: Any, path: str) -> None:
    """配置令牌后，读接口缺少凭证返回 401。"""
    _seed(tmp_path)
    store = build_store(tmp_path / "memory.sqlite")
    client = make_client_for(module, store, tmp_path, token="s3cret")
    assert client.get(path).status_code == 401
