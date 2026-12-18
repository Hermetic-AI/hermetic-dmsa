"""控制台应用装配：健康探针、认证、错误映射与静态前端。"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from dmsa.console.app import create_app
from dmsa.console.app_state import AppState, get_state
from dmsa.console.settings import ConsoleSettings
from dmsa.errors import ConsoleError
from tests.console_support import build_store, make_client, make_settings


def test_health_reports_default_capabilities(tmp_path: Path) -> None:
    """健康探针无需认证，并如实回报默认关闭的能力。"""
    client = make_client(build_store(tmp_path / "memory.sqlite"), tmp_path)

    response = client.get("/api/health")

    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    assert body["capabilities"] == {
        "writes": False,
        "jobs": False,
        "models": False,
        "token_required": False,
    }
    assert body["database"] == "memory.sqlite"


def test_index_page_is_served(tmp_path: Path) -> None:
    """根路径返回控制台前端页面。"""
    client = make_client(build_store(tmp_path / "memory.sqlite"), tmp_path)

    response = client.get("/")

    assert response.status_code == 200
    assert "DMSA Console" in response.text


def test_static_assets_are_served_with_module_mime_types(tmp_path: Path) -> None:
    """ES 模块与样式必须以浏览器可执行的 MIME 类型返回。"""
    client = make_client(build_store(tmp_path / "memory.sqlite"), tmp_path)

    script = client.get("/js/main.js")
    style = client.get("/css/tokens.css")

    assert script.status_code == 200
    assert script.headers["content-type"].startswith("text/javascript")
    assert style.status_code == 200
    assert style.headers["content-type"].startswith("text/css")


def test_unknown_api_path_is_not_swallowed_by_static(tmp_path: Path) -> None:
    """静态挂载不会吞掉未注册的 API 路径。"""
    client = make_client(build_store(tmp_path / "memory.sqlite"), tmp_path)

    assert client.get("/api/does-not-exist").status_code == 404


def test_token_is_required_when_configured(tmp_path: Path) -> None:
    """配置令牌后，缺令牌返回 401，带令牌才放行。"""
    client = make_client(build_store(tmp_path / "memory.sqlite"), tmp_path, token="s3cret")

    assert client.get("/api/overview").status_code == 401
    assert client.get("/api/overview", headers={"x-api-key": "wrong"}).status_code == 401
    ok = client.get("/api/overview", headers={"authorization": "Bearer s3cret"})
    assert ok.status_code == 200


def test_console_error_maps_to_400(tmp_path: Path) -> None:
    """服务层错误转换成 400 并保留可读原因。"""
    client = make_client(build_store(tmp_path / "memory.sqlite"), tmp_path)

    response = client.get("/api/memories", params={"sort": "bogus"})

    assert response.status_code == 400
    assert "sort" in response.json()["detail"]


def test_settings_reject_missing_database(tmp_path: Path) -> None:
    """数据库不存在时拒绝启动，而不是启动后 500。"""
    with pytest.raises(ConsoleError, match="not found"):
        ConsoleSettings(database=tmp_path / "missing.sqlite", repo_root=tmp_path)


def test_settings_reject_invalid_port(tmp_path: Path) -> None:
    """端口越界时拒绝启动。"""
    path = build_store(tmp_path / "memory.sqlite")
    with pytest.raises(ConsoleError, match="port"):
        ConsoleSettings(database=path, repo_root=tmp_path, port=0)


def test_state_exposes_lazy_memory_and_rsi(tmp_path: Path) -> None:
    """可写记忆与 RSI 协调器惰性创建，重复调用返回同一实例。"""
    settings = make_settings(build_store(tmp_path / "memory.sqlite"), tmp_path)
    state = AppState(settings)
    try:
        assert state.memory() is state.memory()
        assert state.rsi() is state.rsi()
    finally:
        state.close()
        state.close()


def test_get_state_requires_initialized_app() -> None:
    """未装配状态的应用访问控制台状态时报错。"""

    class _Request:
        class app:
            class state:
                console = None

    with pytest.raises(ConsoleError, match="not initialized"):
        get_state(_Request())  # type: ignore[arg-type]


def test_real_app_registers_every_router(tmp_path: Path) -> None:
    """真实应用必须挂载全部已实现的板块路由（防止漏注册）。"""
    settings = make_settings(build_store(tmp_path / "memory.sqlite"), tmp_path)

    app = create_app(settings)
    paths = set(app.openapi()["paths"])

    for expected in (
        "/api/overview",
        "/api/timeline",
        "/api/facets",
        "/api/capabilities",
        "/api/memories",
        "/api/memories/{chunk_id}",
        "/api/search/sparse",
        "/api/search/explain",
        "/api/search/hybrid",
        "/api/search/as-of",
        "/api/search/rsi",
        "/api/graph",
        "/api/governance/trust",
        "/api/governance/effectiveness",
        "/api/conflicts",
        "/api/procedures",
        "/api/consolidations",
        "/api/transfers",
        "/api/eval/runs",
        "/api/eval/leaderboard",
        "/api/eval/compare",
        "/api/eval/templates",
        "/api/eval/jobs",
        "/api/rsi/policy",
        "/api/rsi/events",
        "/api/rsi/traces",
        "/api/rsi/diagnostics",
        "/api/rsi/task-results",
        "/api/training/cases",
        "/api/training/sandbox",
        "/api/datasets",
        "/api/datasets/{key}/splits",
        "/api/systems",
        "/api/systems/{key}/dry-run",
        "/api/experiments",
        "/api/experiments/{exp}/compare",
        "/api/experiments/{exp}/cases",
        "/api/experiments/{exp}/stream",
        "/api/experiments/{exp}/retry-failed",
        "/api/manifests",
        "/api/audit",
        "/api/health",
    ):
        assert expected in paths, expected


def test_create_app_registers_console_state(tmp_path: Path) -> None:
    """应用状态里挂载了控制台状态对象。"""
    settings = make_settings(build_store(tmp_path / "memory.sqlite"), tmp_path)

    app = create_app(settings)

    assert isinstance(app.state.console, AppState)
    assert TestClient(app).get("/api/health").status_code == 200
