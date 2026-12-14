"""评测产物接口层：异常产物的索引、详情、行分页与 sidecar 生命周期。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from dmsa.console.services import eval_sidecar
from tests.test_console_eval_artifact import (
    _Clients,
    _coding,
    _write,
    clients,
)

__all__ = ["clients"]


def _results(tmp_path: Path) -> Path:
    """返回结果目录。"""
    return tmp_path / "benchmarks" / "results"


def test_oversized_artifact_is_not_indexed(
    clients: _Clients, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """超过体积上限的产物不进索引列表，只记警告。"""
    from dmsa.console.services import eval_index as index_module

    _write(_results(tmp_path), "big.json", json.dumps(_coding()))
    monkeypatch.setattr(index_module, "MAX_ARTIFACT_BYTES", 1)

    assert clients["index"].get("/api/eval/runs").json()["count"] == 0
    assert clients["index"].get("/api/eval/leaderboard").json()["total"] == 0


def test_malformed_json_is_skipped_and_rejected(clients: _Clients, tmp_path: Path) -> None:
    """无法解析的产物被索引跳过，详情与行分页返回 400。"""
    _write(_results(tmp_path), "broken.json", "{not json")
    _write(_results(tmp_path), "good.json", json.dumps(_coding()))

    runs = clients["index"].get("/api/eval/runs").json()

    assert [run["run_id"] for run in runs["runs"]] == ["good"]
    assert clients["detail"].get("/api/eval/runs/broken").status_code == 400
    assert clients["detail"].get("/api/eval/runs/broken/rows").status_code == 400


def test_missing_fields_yield_empty_detail_and_rows(clients: _Clients, tmp_path: Path) -> None:
    """只有口径字段的产物返回空矩阵与空行分页，而不是报错。"""
    _write(_results(tmp_path), "bare.json", json.dumps({"official_score": None}))

    detail = clients["detail"].get("/api/eval/runs/bare").json()
    rows = clients["detail"].get("/api/eval/runs/bare/rows").json()

    assert detail["metrics_detail"] == {}
    assert detail["noise_levels"] == {}
    assert rows["items"] == []
    assert rows["total"] == 0
    assert rows["pages"] == 1


def test_sidecar_invalidation_through_api(
    clients: _Clients, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """产物更新后 sidecar 失效重建，接口读到新内容。"""
    monkeypatch.setattr(eval_sidecar, "SIZE_THRESHOLD", 1)
    path = _write(_results(tmp_path), "run.json", json.dumps(_coding(rows=4)))
    first = clients["detail"].get("/api/eval/runs/run/rows").json()
    assert first["total"] == 4
    assert eval_sidecar.sidecar_path(path).is_file()

    path.write_text(json.dumps(_coding(rows=9)), encoding="utf-8")
    second = clients["detail"].get("/api/eval/runs/run/rows").json()

    assert second["total"] == 9
    assert len(second["items"]) == 9


def test_unwritable_sidecar_through_api(
    clients: _Clients, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """sidecar 写不进去时接口仍按内存路径返回完整分页。"""
    monkeypatch.setattr(eval_sidecar, "SIZE_THRESHOLD", 1)

    def _denied(*args: Any, **kwargs: Any) -> Any:
        raise PermissionError("read-only file system")

    monkeypatch.setattr(eval_sidecar.tempfile, "mkstemp", _denied)
    path = _write(_results(tmp_path), "run.json", json.dumps(_coding(rows=5)))

    body = clients["detail"].get("/api/eval/runs/run/rows").json()

    assert body["total"] == 5
    assert body["evaluation_type"] == "synthetic_proxy_not_official"
    assert not eval_sidecar.sidecar_path(path).exists()
