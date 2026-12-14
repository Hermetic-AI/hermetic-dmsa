"""审计流水的 HTTP 层：中间件留痕与只读 /api/audit 接口。"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from dmsa.console.services.console_audit import AUDIT_FILE, ConsoleAuditStore
from tests.console_support import build_store, make_client, make_settings
from tests.test_console_audit import _row


def _audit_path(tmp_path: Path) -> Path:
    """返回真实应用里审计库的路径。"""
    return make_settings(build_store(tmp_path / "memory.sqlite"), tmp_path).jobs_root / AUDIT_FILE


# --------------------------------------------------------------------------- 中间件


def test_denied_write_is_audited(tmp_path: Path) -> None:
    """未开启写能力时 403 也要留痕，并记录被拒绝的原因。"""
    client = make_client(build_store(tmp_path / "memory.sqlite"), tmp_path)

    denied = client.post("/api/governance/forget", json={"scope": "repo-a"})

    assert denied.status_code == 403
    item = client.get("/api/audit").json()["items"][0]
    assert item["action"] == "governance.forget"
    assert item["scope"] == "repo-a"
    assert item["status"] == 403
    assert item["ok"] is False
    assert item["actor"] == "local"
    assert "capability" in item["detail"]


def test_successful_write_is_audited(tmp_path: Path) -> None:
    """成功的写请求记为 ok，路径与方法如实落盘。"""
    client = make_client(build_store(tmp_path / "memory.sqlite"), tmp_path, allow_writes=True)

    response = client.post(
        "/api/governance/forget", json={"scope": "repo-a", "floor": 1.0, "min_age_days": 0}
    )

    assert response.status_code == 200
    item = client.get("/api/audit").json()["items"][0]
    assert item["action"] == "governance.forget"
    assert item["method"] == "POST"
    assert item["path"] == "/api/governance/forget"
    assert item["status"] == 200
    assert item["ok"] is True
    assert item["detail"] == ""


def test_job_cancel_action_is_audited(tmp_path: Path) -> None:
    """任务取消路径派生出 eval.jobs.cancel，即使任务不存在或能力未开启。"""
    client = make_client(build_store(tmp_path / "memory.sqlite"), tmp_path)

    response = client.post("/api/eval/jobs/1730000000-abcd/cancel")

    assert response.status_code == 403
    item = client.get("/api/audit").json()["items"][0]
    assert item["action"] == "eval.jobs.cancel"
    assert item["path"] == "/api/eval/jobs/1730000000-abcd/cancel"


def test_read_requests_are_not_audited(tmp_path: Path) -> None:
    """只读请求与非 /api 路径不写审计。"""
    client = make_client(build_store(tmp_path / "memory.sqlite"), tmp_path)

    client.get("/api/health")
    client.get("/api/overview")
    client.get("/")

    assert client.get("/api/audit").json()["total"] == 0


def test_unknown_mutating_path_is_audited(tmp_path: Path) -> None:
    """未注册的变更路径同样留痕，动作退化成 http.post。"""
    client = make_client(build_store(tmp_path / "memory.sqlite"), tmp_path)

    response = client.post("/api/does-not-exist", json={})

    assert response.status_code >= 400
    item = client.get("/api/audit").json()["items"][0]
    assert item["action"] == "http.post"
    assert item["status"] == response.status_code
    assert item["ok"] is False


def test_actor_is_derived_from_bearer_token(tmp_path: Path) -> None:
    """带令牌的请求记录令牌哈希前缀，缺令牌的 401 记为 local。"""
    client = make_client(build_store(tmp_path / "memory.sqlite"), tmp_path, token="s3cret")

    unauthorized = client.post("/api/governance/forget", json={"scope": "repo-a"})
    authorized = client.post(
        "/api/governance/forget",
        json={"scope": "repo-a"},
        headers={"authorization": "Bearer s3cret"},
    )

    assert unauthorized.status_code == 401
    assert authorized.status_code == 403
    items = client.get("/api/audit", headers={"authorization": "Bearer s3cret"}).json()["items"]
    digest = hashlib.sha256(b"s3cret").hexdigest()[:8]
    assert [item["actor"] for item in items] == [f"token:{digest}", "local"]


def test_large_body_does_not_break_the_request(tmp_path: Path) -> None:
    """超过 64 KB 的请求体不再解析 scope，但请求本身必须照常完成。"""
    client = make_client(build_store(tmp_path / "memory.sqlite"), tmp_path)
    payload = {"scope": "repo-a", "padding": "x" * 100_000}

    response = client.post("/api/governance/forget", json=payload)

    assert response.status_code == 403
    item = client.get("/api/audit").json()["items"][0]
    assert item["scope"] == ""
    assert item["status"] == 403


def test_audit_write_failure_does_not_break_the_request(tmp_path: Path) -> None:
    """审计落盘抛错时请求照常返回，只记 warning。"""
    client = make_client(build_store(tmp_path / "memory.sqlite"), tmp_path)

    def _boom(row: dict[str, Any]) -> None:
        """模拟审计存储意外抛错。"""
        raise RuntimeError("audit backend exploded")

    client.app.state.audit.append = _boom  # type: ignore[method-assign]
    response = client.post("/api/governance/forget", json={"scope": "repo-a"})

    assert response.status_code == 403


# --------------------------------------------------------------------------- 接口


def test_audit_endpoint_returns_envelope(tmp_path: Path) -> None:
    """接口返回 available / items / total / page / page_size / pages。"""
    client = make_client(build_store(tmp_path / "memory.sqlite"), tmp_path)
    client.post("/api/governance/forget", json={"scope": "repo-a"})

    body = client.get("/api/audit").json()

    assert set(body) == {"available", "items", "total", "page", "page_size", "pages"}
    assert body["available"] is True
    assert body["total"] == 1
    assert body["page_size"] == 40


def test_audit_endpoint_filters_and_paginates(tmp_path: Path) -> None:
    """过滤与分页参数原样透传到存储层。"""
    path = _audit_path(tmp_path)
    store = ConsoleAuditStore(path)
    store.append(_row(action="governance.forget", scope="repo-a", status=200))
    store.append(_row(action="governance.forget", scope="repo-b", status=403, ok=0))
    store.append(_row(action="http.post", scope="repo-a", status=200))
    client = make_client(build_store(tmp_path / "memory.sqlite"), tmp_path)

    filtered = client.get("/api/audit", params={"action": "governance.forget"}).json()
    beyond = client.get(
        "/api/audit", params={"action": "governance.forget", "page": 3, "page_size": 1}
    ).json()
    by_status = client.get("/api/audit", params={"status": 403}).json()

    assert filtered["total"] == 2
    assert beyond["items"] == []
    assert beyond["pages"] == 2
    assert by_status["total"] == 1
    assert by_status["items"][0]["scope"] == "repo-b"


def test_audit_endpoint_rejects_invalid_params(tmp_path: Path) -> None:
    """非法分页与状态码参数返回 400，而不是静默回退。"""
    client = make_client(build_store(tmp_path / "memory.sqlite"), tmp_path)

    assert client.get("/api/audit", params={"page": 0}).status_code == 400
    assert client.get("/api/audit", params={"page_size": 201}).status_code == 400
    assert client.get("/api/audit", params={"page_size": "abc"}).status_code == 400
    assert client.get("/api/audit", params={"status": "abc"}).status_code == 400


def test_audit_endpoint_requires_read_capability(tmp_path: Path) -> None:
    """配置令牌后审计接口同样受只读门禁保护。"""
    client = make_client(build_store(tmp_path / "memory.sqlite"), tmp_path, token="s3cret")

    assert client.get("/api/audit").status_code == 401
    assert client.get("/api/audit", headers={"x-api-key": "s3cret"}).status_code == 200


def test_audit_router_is_registered_in_real_app(tmp_path: Path) -> None:
    """真实应用必须挂载审计路由。"""
    client: TestClient = make_client(build_store(tmp_path / "memory.sqlite"), tmp_path)

    assert "/api/audit" in client.app.openapi()["paths"]
