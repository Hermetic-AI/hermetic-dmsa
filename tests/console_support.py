"""控制台测试共用的记忆库夹具与 TestClient 工厂。"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from dmsa.console.app import create_app
from dmsa.console.settings import ConsoleSettings
from dmsa.memory import CodingMemory, SourceMessage


def build_store(path: Path) -> Path:
    """写入两个 scope 的可重复记忆数据并返回数据库路径。"""
    memory = CodingMemory(path)
    memory.add(
        "bug-request",
        "repo-a",
        "session-a",
        [
            SourceMessage(
                "assistant",
                "Bug: cache returns stale data in src/cache.py\n"
                "Root cause: revision is not incremented\n"
                "Fix: update revision in CacheStore\npytest: 3 passed",
                timestamp=1_700_000_000,
            )
        ],
    )
    memory.add(
        "feature-request",
        "repo-b",
        "session-b",
        [
            SourceMessage(
                "tool",
                "Feature: add support for cache export\nImplementation: add export_cache",
                timestamp=1_710_000_000,
            )
        ],
    )
    memory.add(
        "bug-request-2",
        "repo-a",
        "session-c",
        [
            SourceMessage(
                "user",
                "Bug: retry loop never backs off in src/retry.py\nRoot cause: fixed delay\n"
                "Fix: exponential backoff in retry.py\npytest: 2 passed",
                timestamp=1_720_000_000,
            )
        ],
    )
    memory.close()
    return path


def make_settings(path: Path, tmp_path: Path, **overrides: Any) -> ConsoleSettings:
    """构造指向临时仓库根的控制台设置。"""
    defaults: dict[str, Any] = {
        "database": path,
        "repo_root": tmp_path,
        "host": "127.0.0.1",
        "port": 8765,
        "token": "",
    }
    defaults.update(overrides)
    return ConsoleSettings(**defaults)


def make_client(path: Path, tmp_path: Path, **overrides: Any) -> TestClient:
    """构造已装载记忆库的控制台 TestClient。"""
    return TestClient(create_app(make_settings(path, tmp_path, **overrides)))


def make_client_for(module: Any, path: Path, tmp_path: Path, **overrides: Any) -> TestClient:
    """只挂载单个路由模块的 TestClient。

    用于单模块测试：不必修改 :mod:`dmsa.console.api` 的注册表，也能拿到
    与真实应用一致的异常映射与安全依赖。
    """
    from fastapi import FastAPI

    from dmsa.console.app import _install_error_handlers
    from dmsa.console.app_state import AppState

    settings = make_settings(path, tmp_path, **overrides)
    app = FastAPI()
    state = AppState(settings)
    app.state.console = state
    _install_error_handlers(app)
    app.include_router(module.build_router(state), prefix="/api")
    return TestClient(app)


def wait_for_status(manager: Any, job_id: str, timeout: float = 5.0) -> dict[str, Any]:
    """轮询任务直到离开 running 状态。"""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        snapshot: dict[str, Any] = manager.get(job_id)
        if snapshot["status"] != "running":
            return snapshot
        time.sleep(0.01)
    raise AssertionError("job did not finish in time")
