"""后台任务历史持久化、日志读取与重启迁移。"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest

from dmsa.console.services.job_runner import JobManager
from dmsa.console.services.job_store import (
    RESTART_ERROR,
    TABLE,
    JobStore,
    load_records,
    read_log,
)
from dmsa.console.settings import ConsoleSettings
from dmsa.errors import ConsoleError
from tests.console_support import build_store, make_settings, wait_for_status

SNAPSHOT_KEYS = {
    "job_id",
    "kind",
    "name",
    "status",
    "argv",
    "params",
    "started_at",
    "queued_at",
    "finished_at",
    "exit_code",
    "error",
    "result",
    "log_available",
    "batch_id",
    "queue_position",
}


def _settings(tmp_path: Path) -> ConsoleSettings:
    """构造带假 benchmarks 包与结果目录的设置。"""
    (tmp_path / "benchmarks" / "coding" / "fixtures").mkdir(parents=True)
    (tmp_path / "benchmarks" / "__init__.py").write_text("", encoding="utf-8")
    (tmp_path / "benchmarks" / "coding" / "fixtures" / "mini.json").write_text(
        json.dumps({"schema_version": 1, "tasks": []}), encoding="utf-8"
    )
    (tmp_path / "benchmarks" / "results").mkdir(parents=True)
    return make_settings(build_store(tmp_path / "memory.sqlite"), tmp_path)


def _row(job_id: str, status: str, **overrides: Any) -> dict[str, Any]:
    """构造一条落盘用的任务记录。"""
    row: dict[str, Any] = {
        "job_id": job_id,
        "kind": "process",
        "name": "coding-proxy",
        "status": status,
        "argv": ["-m", "benchmarks.coding"],
        "params": {"seed": 17},
        "started_at": 1.0,
        "queued_at": 1.0,
        "finished_at": None,
        "exit_code": None,
        "error": None,
        "result": None,
        "log_path": None,
        "batch_id": None,
    }
    row.update(overrides)
    return row


def test_snapshot_exposes_the_contract_keys(tmp_path: Path) -> None:
    """任务快照字段固定：历史、排队与批量字段都必须存在。"""
    manager = JobManager(_settings(tmp_path))

    snapshot = manager.launch_callable("evolve", lambda: {"ok": 1})
    finished = wait_for_status(manager, snapshot["job_id"])

    assert set(finished) == SNAPSHOT_KEYS
    assert finished["queued_at"] is None
    assert finished["batch_id"] is None
    assert finished["queue_position"] is None


def test_history_survives_manager_restart(tmp_path: Path) -> None:
    """重启后历史任务仍可列出、查询并读取磁盘上的日志。"""
    settings = _settings(tmp_path)
    manager = JobManager(settings)
    snapshot = manager.launch_callable("evolve", lambda: {"activated": True})
    wait_for_status(manager, snapshot["job_id"])

    restarted = JobManager(settings)
    found = restarted.get(snapshot["job_id"])

    assert [item["job_id"] for item in restarted.list()] == [snapshot["job_id"]]
    assert found["status"] == "succeeded"
    assert found["result"] == {"activated": True}
    assert found["log_available"] is True
    assert "activated" in restarted.log(snapshot["job_id"])["text"]


def test_interrupted_jobs_are_failed_after_restart(tmp_path: Path) -> None:
    """上次遗留的 running / queued 记录重启后改判失败，并回写历史库。"""
    settings = _settings(tmp_path)
    store = JobStore(settings.jobs_root / "jobs.sqlite")
    store.save(_row("job-running", "running"))
    store.save(_row("job-queued", "queued"))
    store.save(_row("job-done", "succeeded", finished_at=2.0, exit_code=0))

    manager = JobManager(settings)
    running = manager.get("job-running")
    queued = manager.get("job-queued")

    assert running["status"] == "failed"
    assert queued["status"] == "failed"
    assert running["error"] == RESTART_ERROR
    assert queued["error"] == RESTART_ERROR
    assert running["finished_at"] is not None
    assert manager.get("job-done")["status"] == "succeeded"
    assert JobManager(settings).get("job-running")["status"] == "failed"


def test_history_is_written_on_every_transition(tmp_path: Path) -> None:
    """每次状态变化都落盘：进程内任务失败后历史里就是失败。"""
    settings = _settings(tmp_path)

    def _boom() -> dict[str, Any]:
        raise RuntimeError("secret internal detail")

    manager = JobManager(settings)
    snapshot = manager.launch_callable("evolve", _boom)
    wait_for_status(manager, snapshot["job_id"])

    assert JobManager(settings).get(snapshot["job_id"])["error"] == "RuntimeError"


def test_store_creates_parent_directories(tmp_path: Path) -> None:
    """历史库会按需创建父目录。"""
    path = tmp_path / "deep" / "nested" / "jobs.sqlite"

    store = JobStore(path)

    assert path.is_file()
    assert store.load() == []


def test_store_degrades_when_history_is_unusable(tmp_path: Path) -> None:
    """历史库不可用时降级为纯内存模式，任务本身照常执行。"""
    settings = _settings(tmp_path)
    (settings.jobs_root).parent.mkdir(parents=True, exist_ok=True)
    settings.jobs_root.write_text("not a directory", encoding="utf-8")
    manager = JobManager(settings)

    snapshot = manager.launch_callable("evolve", lambda: {"ok": 1})
    finished = wait_for_status(manager, snapshot["job_id"])

    assert finished["status"] == "succeeded"
    assert finished["log_available"] is False
    assert manager.log(snapshot["job_id"]) == {"offset": 0, "text": "", "size": 0, "eof": True}


def test_corrupt_json_columns_fall_back_to_empty(tmp_path: Path) -> None:
    """JSON 列损坏时按空值处理，不让整张历史表不可读。"""
    settings = _settings(tmp_path)
    store = JobStore(settings.jobs_root / "jobs.sqlite")
    with sqlite3.connect(settings.jobs_root / "jobs.sqlite") as db:
        db.execute(
            f"INSERT INTO {TABLE} (job_id, kind, name, status, argv, params, started_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            ("broken", "process", "coding-proxy", "succeeded", "{oops", "[]", 1.0),
        )

    records = load_records(store)

    assert len(records) == 1
    assert records[0].argv == ()
    assert records[0].params == {}
    assert records[0].result is None


def test_read_log_handles_missing_file(tmp_path: Path) -> None:
    """日志缺失时返回空信封，偏移与大小都归零。"""
    assert read_log(None) == {"offset": 0, "text": "", "size": 0, "eof": True}
    assert read_log(tmp_path / "missing.log") == {"offset": 0, "text": "", "size": 0, "eof": True}


def test_list_rejects_unknown_status_filter(tmp_path: Path) -> None:
    """状态过滤只接受已知状态值。"""
    manager = JobManager(_settings(tmp_path))

    assert manager.list("succeeded") == []
    with pytest.raises(ConsoleError, match="unknown job status"):
        manager.list("nope")
