"""评测任务接口：白名单模板、启动、状态、日志与取消。"""

from __future__ import annotations

import json
import threading
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from dmsa.console.api import eval_jobs
from dmsa.console.services import job_runner as runner_module
from tests.console_support import build_store, make_client_for
from tests.test_console_eval import _Clients, _Job, _seed, clients

__all__ = ["clients"]

_JOB_BODY = {"template": "coding-proxy", "params": {}}


def _jobs_client(tmp_path: Path) -> TestClient:
    """构造未开启任务能力的任务路由客户端。"""
    return make_client_for(eval_jobs, build_store(tmp_path / "memory.sqlite"), tmp_path)


def _fake_popen(argv: list[str], **kwargs: Any) -> Any:
    """假子进程工厂：写日志并阻塞到被终止。"""
    Path(str(kwargs["stdout"].name)).write_text("running benchmark\n", encoding="utf-8")
    stop = threading.Event()
    return SimpleNamespace(wait=lambda: (stop.wait(5), 0)[1], poll=lambda: None, terminate=stop.set)


@pytest.fixture
def running_job(clients: _Clients, monkeypatch: pytest.MonkeyPatch) -> _Job:
    """启动一个保持运行状态的假评测任务。"""
    monkeypatch.setattr(runner_module.subprocess, "Popen", _fake_popen)
    response = clients["jobs"].post("/api/eval/jobs", json=_JOB_BODY)
    assert response.status_code == 200
    return response.json()


def test_templates_expose_allowlisted_runners(tmp_path: Path) -> None:
    """模板清单只需只读能力，固定为白名单模板且不含危险参数。"""
    body = _jobs_client(tmp_path).get("/api/eval/templates").json()
    serialized = json.dumps(body)
    assert {item["key"] for item in body["templates"]} == {
        "coding-proxy",
        "vertical-longmemeval",
        "coding-selftest",
        "vertical-travel",
    }
    assert "agent-argv" not in serialized
    assert "api-key" not in serialized


def test_launch_starts_allowlisted_job(clients: _Clients, monkeypatch: Any) -> None:
    """启动接口只接受白名单模板并返回任务快照；启动前列表为空。"""
    monkeypatch.setattr(runner_module.subprocess, "Popen", _fake_popen)
    assert clients["jobs"].get("/api/eval/jobs").json()["count"] == 0
    response = clients["jobs"].post(
        "/api/eval/jobs", json={"template": "coding-proxy", "params": {"seed": 3}}
    )
    snapshot = response.json()
    assert response.status_code == 200
    assert snapshot["params"]["seed"] == 3
    assert snapshot["argv"][:2] == ["-m", "benchmarks.coding"]


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"template": "rm-rf"},
        {"template": "coding-proxy", "params": {"arms": ["hybrid"]}},
        {"template": "coding-proxy", "params": []},
    ],
)
def test_launch_rejects_unknown_template_and_bad_params(clients: _Clients, body: _Job) -> None:
    """未知模板、越界参数与非法请求体都返回 400。"""
    assert clients["jobs"].post("/api/eval/jobs", json=body).status_code == 400


def test_launch_requires_allow_jobs(tmp_path: Path) -> None:
    """未开启 --allow-jobs 时启动接口返回 403。"""
    _seed(tmp_path)
    response = _jobs_client(tmp_path).post("/api/eval/jobs", json=_JOB_BODY)
    assert response.status_code == 403
    assert "jobs" in response.json()["detail"]


def test_jobs_list_reports_started_job(clients: _Clients, running_job: _Job) -> None:
    """任务列表包含已启动任务的快照。"""
    body = clients["jobs"].get("/api/eval/jobs").json()
    assert body["count"] == 1
    assert body["jobs"][0]["job_id"] == running_job["job_id"]


def test_job_status_and_log_follow_running_job(clients: _Clients, running_job: _Job) -> None:
    """状态接口给出运行中快照，日志接口返回增量信封。"""
    job_id = running_job["job_id"]
    status = clients["jobs"].get(f"/api/eval/jobs/{job_id}").json()
    first = clients["jobs"].get(f"/api/eval/jobs/{job_id}/log").json()
    tail = clients["jobs"].get(f"/api/eval/jobs/{job_id}/log", params={"offset": first["offset"]})
    assert status["status"] == "running"
    assert status["log_available"] is True
    assert "running benchmark" in first["text"]
    assert set(first) >= {"offset", "text", "size", "eof"}
    assert tail.json()["text"] == ""


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("get", "/api/eval/jobs/missing"),
        ("get", "/api/eval/jobs/missing/log"),
        ("post", "/api/eval/jobs/missing/cancel"),
    ],
)
def test_job_endpoints_reject_unknown_id(clients: _Clients, method: str, path: str) -> None:
    """未知任务 ID 在状态、日志与取消接口上都返回 400。"""
    assert getattr(clients["jobs"], method)(path).status_code == 400


def test_cancel_stops_running_job(clients: _Clients, running_job: _Job) -> None:
    """取消接口终止运行中的任务，重复取消返回 503。"""
    job_id = running_job["job_id"]
    first = clients["jobs"].post(f"/api/eval/jobs/{job_id}/cancel")
    second = clients["jobs"].post(f"/api/eval/jobs/{job_id}/cancel")
    assert first.json()["status"] == "cancelled"
    assert second.status_code == 503
