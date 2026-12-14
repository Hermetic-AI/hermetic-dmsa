"""评测任务接口：参数矩阵排队、状态过滤与能力门禁。"""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from dmsa.console.api import eval_jobs
from dmsa.console.serializers import OFFICIAL_BADGE
from dmsa.console.services import job_runner as runner_module
from tests.console_support import build_store, make_client_for

MATRIX_PATH = "/api/eval/jobs/matrix"
JOBS_PATH = "/api/eval/jobs"


def _seed(root: Path) -> None:
    """把假 benchmarks 包与结果目录写进临时仓库根。"""
    fixtures = root / "benchmarks" / "coding" / "fixtures"
    fixtures.mkdir(parents=True, exist_ok=True)
    (root / "benchmarks" / "results").mkdir(parents=True, exist_ok=True)
    (root / "benchmarks" / "__init__.py").write_text("", encoding="utf-8")
    (fixtures / "mini.json").write_text(json.dumps({"tasks": []}), encoding="utf-8")


def _client(tmp_path: Path, **overrides: Any) -> TestClient:
    """构造只挂载任务路由的 TestClient。"""
    _seed(tmp_path)
    store = build_store(tmp_path / "memory.sqlite")
    return make_client_for(eval_jobs, store, tmp_path, **overrides)


def _fast_popen(argv: list[str], **kwargs: Any) -> Any:
    """假子进程工厂：写一行日志后立即成功退出。"""
    Path(str(kwargs["stdout"].name)).write_text("done\n", encoding="utf-8")
    return SimpleNamespace(wait=lambda: 0, poll=lambda: 0, terminate=lambda: None)


class _Gate:
    """假子进程闸门：阻塞到放行为止，用于观察排队状态。"""

    def __init__(self) -> None:
        """准备放行事件。"""
        self.release = threading.Event()

    def popen(self, argv: list[str], **kwargs: Any) -> Any:
        """假子进程工厂：写日志并阻塞到闸门放行。"""
        Path(str(kwargs["stdout"].name)).write_text("running benchmark\n", encoding="utf-8")
        return SimpleNamespace(
            wait=lambda: (self.release.wait(5), 0)[1],
            poll=lambda: None,
            terminate=self.release.set,
        )


def _wait_for(predicate: Callable[[], bool], timeout: float = 5.0) -> None:
    """轮询直到条件成立。"""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.01)
    raise AssertionError("condition was not met in time")


def test_matrix_endpoint_enqueues_jobs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """矩阵接口返回 jobs / count / rejected，并强制本地代理指标徽章。"""
    monkeypatch.setattr(runner_module.subprocess, "Popen", _fast_popen)
    client = _client(tmp_path, allow_jobs=True)

    response = client.post(
        MATRIX_PATH,
        json={
            "template": "coding-proxy",
            "base": {"seed": 1},
            "grid": {"arms": ["no_memory", "sparse"]},
        },
    )
    body = response.json()

    assert response.status_code == 200
    assert body["count"] == 2
    assert body["rejected"] == []
    assert len({job["batch_id"] for job in body["jobs"]}) == 1
    assert all(job["status"] == "queued" for job in body["jobs"])
    assert body["official_score"] is None
    assert body["badge"] == OFFICIAL_BADGE


def test_matrix_endpoint_reports_rejected_combinations(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """非法组合出现在 rejected 里，接口仍然返回 200。"""
    monkeypatch.setattr(runner_module.subprocess, "Popen", _fast_popen)
    client = _client(tmp_path, allow_jobs=True)

    response = client.post(
        MATRIX_PATH,
        json={"template": "coding-proxy", "grid": {"arms": ["no_memory", "hybrid"]}},
    )
    body = response.json()

    assert response.status_code == 200
    assert body["count"] == 1
    assert body["rejected"][0]["params"]["arms"] == "hybrid"
    assert "arms" in body["rejected"][0]["error"]


def test_matrix_endpoint_requires_allow_jobs(tmp_path: Path) -> None:
    """未开启 --allow-jobs 时矩阵接口返回 403。"""
    response = _client(tmp_path).post(
        MATRIX_PATH, json={"template": "coding-proxy", "grid": {"seed": [1]}}
    )

    assert response.status_code == 403
    assert "jobs" in response.json()["detail"]


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"template": "coding-proxy", "base": []},
        {"template": "coding-proxy", "grid": {"seed": []}},
        {"template": "coding-proxy", "grid": {"seed": [1]}, "max_jobs": 99},
        {"template": "coding-proxy", "grid": {"seed": [1]}, "max_jobs": "8"},
    ],
)
def test_matrix_endpoint_rejects_malformed_body(tmp_path: Path, body: dict[str, Any]) -> None:
    """模板缺失、base / grid 形状错误与 max_jobs 越界都返回 400。"""
    client = _client(tmp_path, allow_jobs=True)

    assert client.post(MATRIX_PATH, json=body).status_code == 400


def test_jobs_list_supports_status_filter(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """列表接口同时返回排队与运行中的任务，并支持状态过滤。"""
    gate = _Gate()
    monkeypatch.setattr(runner_module.subprocess, "Popen", gate.popen)
    client = _client(tmp_path, allow_jobs=True)
    queued = client.post(
        MATRIX_PATH, json={"template": "coding-proxy", "grid": {"seed": [1, 2]}}
    ).json()["jobs"]
    _wait_for(lambda: client.get(JOBS_PATH, params={"status": "running"}).json()["count"] == 1)

    everything = client.get(JOBS_PATH).json()
    only_queued = client.get(JOBS_PATH, params={"status": "queued"}).json()
    unknown = client.get(JOBS_PATH, params={"status": "nope"})

    assert everything["count"] == 2
    assert only_queued["count"] == 1
    assert only_queued["jobs"][0]["job_id"] == queued[1]["job_id"]
    assert only_queued["jobs"][0]["queue_position"] == 1
    assert unknown.status_code == 400
    gate.release.set()


def test_queued_job_can_be_cancelled_through_api(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """排队任务可以通过取消接口出队。"""
    gate = _Gate()
    monkeypatch.setattr(runner_module.subprocess, "Popen", gate.popen)
    client = _client(tmp_path, allow_jobs=True)
    queued = client.post(
        MATRIX_PATH, json={"template": "coding-proxy", "grid": {"seed": [1, 2]}}
    ).json()["jobs"]

    response = client.post(f"{JOBS_PATH}/{queued[1]['job_id']}/cancel")

    assert response.status_code == 200
    assert response.json()["status"] == "cancelled"
    assert response.json()["official_score"] is None
    gate.release.set()
