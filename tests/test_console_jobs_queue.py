"""后台任务排队、参数矩阵与排队取消。"""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from dmsa.console.services import job_runner as runner_module
from dmsa.console.services.job_runner import JobManager
from dmsa.console.settings import ConsoleSettings
from dmsa.errors import ConsoleError, ConsoleJobError
from tests.console_support import build_store, make_settings

TERMINAL = ("succeeded", "failed", "cancelled")


def _settings(tmp_path: Path) -> ConsoleSettings:
    """构造带假 benchmarks 包与结果目录的设置。"""
    (tmp_path / "benchmarks" / "coding" / "fixtures").mkdir(parents=True)
    (tmp_path / "benchmarks" / "__init__.py").write_text("", encoding="utf-8")
    (tmp_path / "benchmarks" / "coding" / "fixtures" / "mini.json").write_text(
        json.dumps({"schema_version": 1, "tasks": []}), encoding="utf-8"
    )
    (tmp_path / "benchmarks" / "results").mkdir(parents=True)
    return make_settings(build_store(tmp_path / "memory.sqlite"), tmp_path)


def _fast_popen(argv: list[str], **kwargs: Any) -> Any:
    """假子进程工厂：写一行日志后立即成功退出。"""
    Path(str(kwargs["stdout"].name)).write_text("done\n", encoding="utf-8")
    return SimpleNamespace(wait=lambda: 0, poll=lambda: 0, terminate=lambda: None)


class _Gate:
    """假子进程闸门：记录启动次数并阻塞到放行为止。"""

    def __init__(self) -> None:
        """准备放行事件与启动记录。"""
        self.started: list[list[str]] = []
        self.release = threading.Event()

    def popen(self, argv: list[str], **kwargs: Any) -> Any:
        """假子进程工厂：写日志并阻塞到闸门放行。"""
        self.started.append(list(argv))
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


def _wait(manager: JobManager, job_id: str, timeout: float = 5.0) -> dict[str, Any]:
    """轮询任务直到离开 queued / running 状态。"""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        snapshot = manager.get(job_id)
        if snapshot["status"] in TERMINAL:
            return snapshot
        time.sleep(0.01)
    raise AssertionError("job did not finish in time")


def test_enqueue_starts_job_when_idle(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """空闲时入队任务立即被工作线程启动，快照先落在 queued。"""
    monkeypatch.setattr(runner_module.subprocess, "Popen", _fast_popen)
    manager = JobManager(_settings(tmp_path))

    snapshot = manager.enqueue("coding-proxy", {"seed": 3})
    finished = _wait(manager, snapshot["job_id"])

    assert snapshot["status"] == "queued"
    assert snapshot["queue_position"] == 1
    assert snapshot["queued_at"] is not None
    assert snapshot["batch_id"] is None
    assert finished["status"] == "succeeded"
    assert finished["queue_position"] is None
    assert finished["exit_code"] == 0


def test_queue_runs_one_job_at_a_time(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """并发 1：前一个任务没结束前，排队任务保持 queued 且位置为 1。"""
    gate = _Gate()
    monkeypatch.setattr(runner_module.subprocess, "Popen", gate.popen)
    manager = JobManager(_settings(tmp_path))
    running = manager.launch("coding-proxy", {})
    queued = manager.enqueue("coding-proxy", {"seed": 5})

    waiting = manager.get(queued["job_id"])

    assert len(gate.started) == 1
    assert waiting["status"] == "queued"
    assert waiting["queue_position"] == 1
    gate.release.set()
    assert _wait(manager, running["job_id"])["status"] == "succeeded"
    assert _wait(manager, queued["job_id"])["status"] == "succeeded"
    assert len(gate.started) == 2


def test_enqueue_validates_like_launch(tmp_path: Path) -> None:
    """入队与启动共用同一套白名单校验，非法参数不入队。"""
    manager = JobManager(_settings(tmp_path))

    with pytest.raises(ConsoleError, match="arms"):
        manager.enqueue("coding-proxy", {"arms": ["hybrid"]})
    with pytest.raises(ConsoleError, match="unknown job template"):
        manager.enqueue("rm-rf", {})
    assert manager.list() == []


def test_enqueue_requires_benchmarks_package(tmp_path: Path) -> None:
    """仓库根下没有 benchmarks 时入队与矩阵入队都拒绝。"""
    manager = JobManager(make_settings(build_store(tmp_path / "memory.sqlite"), tmp_path))

    with pytest.raises(ConsoleJobError, match="benchmarks"):
        manager.enqueue("coding-proxy", {})
    with pytest.raises(ConsoleJobError, match="benchmarks"):
        manager.enqueue_matrix("coding-proxy", {}, {"seed": [1]})


def test_cancel_drops_queued_job(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """排队任务可直接取消：出队、状态 cancelled、不产生进程。"""
    gate = _Gate()
    monkeypatch.setattr(runner_module.subprocess, "Popen", gate.popen)
    manager = JobManager(_settings(tmp_path))
    manager.launch("coding-proxy", {})
    queued = manager.enqueue("coding-proxy", {"seed": 5})

    cancelled = manager.cancel(queued["job_id"])

    assert cancelled["status"] == "cancelled"
    assert cancelled["queue_position"] is None
    assert cancelled["finished_at"] is not None
    with pytest.raises(ConsoleJobError, match="not running"):
        manager.cancel(queued["job_id"])
    gate.release.set()
    _wait_for(lambda: manager.get(queued["job_id"])["status"] == "cancelled")
    assert len(gate.started) == 1


def test_list_filters_by_status(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """列表可按状态过滤，排队与运行中的任务都能筛出来。"""
    gate = _Gate()
    monkeypatch.setattr(runner_module.subprocess, "Popen", gate.popen)
    manager = JobManager(_settings(tmp_path))
    manager.launch("coding-proxy", {})
    queued = manager.enqueue("coding-proxy", {"seed": 5})

    assert [item["job_id"] for item in manager.list("queued")] == [queued["job_id"]]
    assert [item["status"] for item in manager.list("running")] == ["running"]
    gate.release.set()
    _wait(manager, queued["job_id"])


def test_matrix_expands_grid_with_unique_outputs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """矩阵按笛卡尔积展开，同批共享 batch_id 且输出文件名互不冲突。"""
    monkeypatch.setattr(runner_module.subprocess, "Popen", _fast_popen)
    manager = JobManager(_settings(tmp_path))

    body = manager.enqueue_matrix("coding-proxy", {"seed": 1}, {"arms": ["no_memory", "sparse"]})

    assert body["count"] == 2
    assert body["rejected"] == []
    assert [job["params"]["out"] for job in body["jobs"]] == [
        "benchmarks/results/console-coding-proxy-1.json",
        "benchmarks/results/console-coding-proxy-2.json",
    ]
    assert len({job["batch_id"] for job in body["jobs"]}) == 1
    assert [job["params"]["seed"] for job in body["jobs"]] == [1, 1]
    for job in body["jobs"]:
        assert _wait(manager, job["job_id"])["status"] == "succeeded"


def test_matrix_keeps_grid_output_names(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """out 出现在 grid 里时按用户给的名字走，不再追加序号。"""
    monkeypatch.setattr(runner_module.subprocess, "Popen", _fast_popen)
    manager = JobManager(_settings(tmp_path))

    body = manager.enqueue_matrix("coding-proxy", {}, {"out": ["a.json", "b.json"]})

    assert [job["params"]["out"] for job in body["jobs"]] == [
        "benchmarks/results/a.json",
        "benchmarks/results/b.json",
    ]


def test_matrix_rejects_invalid_combinations(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """非法组合只进 rejected，绝不抛错；合法组合照常入队。"""
    monkeypatch.setattr(runner_module.subprocess, "Popen", _fast_popen)
    manager = JobManager(_settings(tmp_path))

    body = manager.enqueue_matrix("coding-proxy", {}, {"arms": ["no_memory", "hybrid"]})

    assert body["count"] == 1
    assert len(body["rejected"]) == 1
    assert body["rejected"][0]["params"]["arms"] == "hybrid"
    assert "arms" in body["rejected"][0]["error"]
    assert _wait(manager, body["jobs"][0]["job_id"])["status"] == "succeeded"


def test_matrix_respects_max_jobs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """超出 max_jobs 的组合进入 rejected，不抛错。"""
    monkeypatch.setattr(runner_module.subprocess, "Popen", _fast_popen)
    manager = JobManager(_settings(tmp_path))

    body = manager.enqueue_matrix("coding-proxy", {}, {"seed": [1, 2, 3]}, max_jobs=2)

    assert body["count"] == 2
    assert len(body["rejected"]) == 1
    assert "max_jobs" in body["rejected"][0]["error"]


def test_matrix_caps_max_jobs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """max_jobs 上限 32：越界报错，边界值可用。"""
    monkeypatch.setattr(runner_module.subprocess, "Popen", _fast_popen)
    manager = JobManager(_settings(tmp_path))

    with pytest.raises(ConsoleError, match="max_jobs"):
        manager.enqueue_matrix("coding-proxy", {}, {"seed": [1]}, max_jobs=33)
    with pytest.raises(ConsoleError, match="max_jobs"):
        manager.enqueue_matrix("coding-proxy", {}, {"seed": [1]}, max_jobs=0)
    assert manager.enqueue_matrix("coding-proxy", {}, {"seed": [1]}, max_jobs=32)["count"] == 1


def test_matrix_accepts_empty_grid(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """空 grid 退化成单个任务，base 参数原样生效。"""
    monkeypatch.setattr(runner_module.subprocess, "Popen", _fast_popen)
    manager = JobManager(_settings(tmp_path))

    body = manager.enqueue_matrix("coding-proxy", {"seed": 9}, {})

    assert body["count"] == 1
    assert body["jobs"][0]["params"]["seed"] == 9


def test_matrix_rejects_malformed_grid(tmp_path: Path) -> None:
    """grid 取值必须是非空列表，base 与 grid 必须是对象。"""
    manager = JobManager(_settings(tmp_path))

    with pytest.raises(ConsoleError, match="grid"):
        manager.enqueue_matrix("coding-proxy", {}, {"seed": []})
    with pytest.raises(ConsoleError, match="base and grid"):
        manager.enqueue_matrix("coding-proxy", [], {})  # type: ignore[arg-type]
    assert manager.list() == []


def test_queue_marks_unstartable_job_failed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """子进程起不来时排队任务落 failed，队列继续消费下一个任务。"""
    calls: list[str] = []

    def _flaky_popen(argv: list[str], **kwargs: Any) -> Any:
        """假子进程工厂：第一次启动抛 OSError，之后立即成功退出。"""
        calls.append(argv[0])
        if len(calls) == 1:
            raise OSError("no process")
        Path(str(kwargs["stdout"].name)).write_text("done\n", encoding="utf-8")
        return SimpleNamespace(wait=lambda: 0, poll=lambda: 0, terminate=lambda: None)

    monkeypatch.setattr(runner_module.subprocess, "Popen", _flaky_popen)
    manager = JobManager(_settings(tmp_path))
    body = manager.enqueue_matrix("coding-proxy", {}, {"seed": [1, 2]})

    first = _wait(manager, body["jobs"][0]["job_id"])
    second = _wait(manager, body["jobs"][1]["job_id"])

    assert first["status"] == "failed"
    assert first["error"] == "cannot start benchmark process"
    assert second["status"] == "succeeded"
