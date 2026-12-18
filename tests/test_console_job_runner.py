"""后台任务模板与执行器。"""

from __future__ import annotations

import json
import logging
import time
from pathlib import Path
from typing import Any

import pytest

from dmsa.console.services import job_runner as runner_module
from dmsa.console.services.job_runner import JobManager
from dmsa.console.services.job_templates import (
    build_argv,
    describe_templates,
)
from dmsa.console.settings import ConsoleSettings
from dmsa.errors import ConsoleError, ConsoleJobError
from tests.console_support import build_store, make_settings, wait_for_status


def _settings(tmp_path: Path) -> ConsoleSettings:
    """构造带假 benchmarks 包与结果目录的设置。"""
    (tmp_path / "benchmarks" / "coding" / "fixtures").mkdir(parents=True)
    (tmp_path / "benchmarks" / "__init__.py").write_text("", encoding="utf-8")
    (tmp_path / "benchmarks" / "coding" / "fixtures" / "mini.json").write_text(
        json.dumps({"schema_version": 1, "tasks": []}), encoding="utf-8"
    )
    (tmp_path / "benchmarks" / "results").mkdir(parents=True)
    dataset = tmp_path / "data" / "vertical-eval" / "hf" / "xiaowu0162__longmemeval-cleaned"
    dataset.mkdir(parents=True)
    (dataset / "longmemeval_s_cleaned.json").write_text(
        json.dumps({"schema_version": 1, "items": []}), encoding="utf-8"
    )
    return make_settings(build_store(tmp_path / "memory.sqlite"), tmp_path)


def test_templates_expose_allowlisted_runners() -> None:
    """模板清单固定为白名单模板，且不含可执行任意命令的参数。"""
    keys = {template["key"] for template in describe_templates()}

    assert keys == {
        "coding-proxy",
        "vertical-longmemeval",
        "coding-selftest",
        "vertical-travel",
    }
    serialized = json.dumps(describe_templates())
    assert "agent-argv" not in serialized
    assert "api-key" not in serialized


def test_build_argv_uses_whitelisted_module_and_params(tmp_path: Path) -> None:
    """默认参数生成固定 argv，输出落在结果目录内。"""
    settings = _settings(tmp_path)

    argv, normalized = build_argv("coding-proxy", {}, settings)

    assert argv[:2] == ["-m", "benchmarks.coding"]
    assert "--manifest" in argv
    assert normalized["out"] == "benchmarks/results/console-coding-proxy.json"
    assert normalized["arms"] == ["no_memory"]
    assert argv[-2:] == ["--seed", "17"]


def test_build_argv_rejects_embedding_arms(tmp_path: Path) -> None:
    """需要 embedding 的 arm 一律拒绝，避免隐式联网或付费调用。"""
    settings = _settings(tmp_path)

    with pytest.raises(ConsoleError, match="arms"):
        build_argv("coding-proxy", {"arms": ["hybrid"]}, settings)
    with pytest.raises(ConsoleError, match="arms"):
        build_argv("vertical-longmemeval", {"arms": ["hybrid"]}, settings)


def test_build_argv_rejects_unsafe_output_and_input(tmp_path: Path) -> None:
    """输出名与输入路径都必须落在白名单边界内。"""
    settings = _settings(tmp_path)

    with pytest.raises(ConsoleError, match="out"):
        build_argv("coding-proxy", {"out": "../escape.json"}, settings)
    with pytest.raises(ConsoleError, match="manifest"):
        build_argv("coding-proxy", {"manifest": "../../etc/passwd"}, settings)
    with pytest.raises(ConsoleError, match="manifest"):
        build_argv(
            "coding-proxy", {"manifest": "benchmarks/coding/fixtures/missing.json"}, settings
        )


def test_build_argv_validates_ranges(tmp_path: Path) -> None:
    """整数与整数列表参数越界时报错。"""
    settings = _settings(tmp_path)

    with pytest.raises(ConsoleError, match="seed"):
        build_argv("coding-proxy", {"seed": -1}, settings)
    with pytest.raises(ConsoleError, match="top_ks"):
        build_argv("vertical-longmemeval", {"top_ks": [0]}, settings)
    with pytest.raises(ConsoleError, match="attempts"):
        build_argv("coding-selftest", {"attempts": 0}, settings)


def test_build_argv_items_are_all_strings(tmp_path: Path) -> None:
    """argv 只能包含字符串：Popen 不接受列表或数字。"""
    settings = _settings(tmp_path)

    for key in ("coding-proxy", "vertical-longmemeval", "coding-selftest"):
        argv, normalized = build_argv(key, {}, settings)
        assert all(isinstance(part, str) for part in argv), key
        assert all(isinstance(value, str) for value in normalized["out"].split("/")), key


def test_build_argv_validates_single_choice(tmp_path: Path) -> None:
    """单选枚举参数只接受一个合法值。"""
    settings = _settings(tmp_path)

    argv, normalized = build_argv("coding-selftest", {"history": "analogy"}, settings)

    assert normalized["history"] == "analogy"
    assert argv[argv.index("--history") + 1] == "analogy"
    with pytest.raises(ConsoleError, match="history"):
        build_argv("coding-selftest", {"history": ["case", "none"]}, settings)


def test_build_argv_rejects_unknown_template(tmp_path: Path) -> None:
    """未知模板名直接拒绝。"""
    with pytest.raises(ConsoleError, match="unknown job template"):
        build_argv("rm-rf", {}, _settings(tmp_path))


def test_launch_requires_benchmarks_package(tmp_path: Path) -> None:
    """仓库根下没有 benchmarks 时拒绝启动并给出提示。"""
    settings = make_settings(build_store(tmp_path / "memory.sqlite"), tmp_path)
    manager = JobManager(settings)

    with pytest.raises(ConsoleJobError, match="benchmarks"):
        manager.launch("coding-proxy", {})


def test_callable_job_records_result(tmp_path: Path) -> None:
    """进程内任务完成后记录结果并写入日志。"""
    manager = JobManager(_settings(tmp_path))

    snapshot = manager.launch_callable("evolve", lambda: {"activated": True})
    finished = wait_for_status(manager, snapshot["job_id"])

    assert finished["status"] == "succeeded"
    assert finished["result"] == {"activated": True}
    assert "activated" in manager.log(snapshot["job_id"])["text"]


def test_callable_job_logs_when_logger_is_enabled(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """日志级别打开时结构化字段不得与 LogRecord 保留字段名冲突。"""
    caplog.set_level(logging.INFO, logger="dmsa.console.jobs")
    manager = JobManager(_settings(tmp_path))

    snapshot = manager.launch_callable("evolve", lambda: {"ok": 1})
    finished = wait_for_status(manager, snapshot["job_id"])

    assert finished["status"] == "succeeded"
    assert any("console callable job started" in record.getMessage() for record in caplog.records)


def test_callable_job_records_error_type(tmp_path: Path) -> None:
    """进程内任务异常时只记录错误类型，不泄露内部堆栈。"""

    def _boom() -> dict[str, Any]:
        raise RuntimeError("secret internal detail")

    manager = JobManager(_settings(tmp_path))

    snapshot = manager.launch_callable("evolve", _boom)
    finished = wait_for_status(manager, snapshot["job_id"])

    assert finished["status"] == "failed"
    assert finished["error"] == "RuntimeError"


def test_only_one_job_runs_at_a_time(tmp_path: Path) -> None:
    """并发保护：已有任务在跑时拒绝新任务。"""
    manager = JobManager(_settings(tmp_path))
    started = manager.launch_callable("slow", lambda: time.sleep(0.2) or {})

    with pytest.raises(ConsoleJobError, match="still running"):
        manager.launch_callable("second", lambda: {})

    wait_for_status(manager, started["job_id"])


def test_process_job_lifecycle(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """子进程任务：启动、日志、退出码与取消。"""
    settings = _settings(tmp_path)
    created: list[dict[str, Any]] = []

    class _FakeProcess:
        def __init__(self, argv: list[str], **kwargs: Any) -> None:
            created.append({"argv": argv, **kwargs})
            self.terminated = False
            self._log = Path(str(kwargs["stdout"].name))
            self._write("running benchmark\n")

        def _write(self, text: str) -> None:
            with self._log.open("a", encoding="utf-8") as handle:
                handle.write(text)

        def wait(self) -> int:
            self._write("done\n")
            return 0

        def poll(self) -> int | None:
            return None

        def terminate(self) -> None:
            self.terminated = True

    monkeypatch.setattr(runner_module.subprocess, "Popen", _FakeProcess)
    manager = JobManager(settings)

    snapshot = manager.launch("coding-proxy", {"seed": 3})
    finished = wait_for_status(manager, snapshot["job_id"])

    assert finished["status"] == "succeeded"
    assert finished["exit_code"] == 0
    assert created[0]["shell"] is False
    assert created[0]["cwd"] == settings.repo_root
    assert "running benchmark" in manager.log(snapshot["job_id"])["text"]


def test_cancel_rejects_finished_and_callable_jobs(tmp_path: Path) -> None:
    """已完成任务与进程内任务都不允许取消。"""
    manager = JobManager(_settings(tmp_path))
    snapshot = manager.launch_callable("evolve", lambda: {})
    wait_for_status(manager, snapshot["job_id"])

    with pytest.raises(ConsoleJobError, match="not running"):
        manager.cancel(snapshot["job_id"])
    with pytest.raises(ConsoleError, match="unknown job id"):
        manager.cancel("missing")
    with pytest.raises(ConsoleError, match="unknown job id"):
        manager.get("missing")


def test_log_offset_is_clamped(tmp_path: Path) -> None:
    """日志读取偏移越界时被夹到文件范围内。"""
    manager = JobManager(_settings(tmp_path))
    snapshot = manager.launch_callable("evolve", lambda: {"ok": 1})
    wait_for_status(manager, snapshot["job_id"])

    tail = manager.log(snapshot["job_id"], offset=10**9)

    assert tail["text"] == ""
    assert tail["eof"] is True
