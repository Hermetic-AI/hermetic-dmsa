"""RSI 控制台只读接口：策略、事件、轨迹详情、诊断与任务结果。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from dmsa.console.api import rsi_read
from dmsa.console.services import rsi_service
from dmsa.errors import ConsoleError
from dmsa.gradient.feedback import RetrievalFeedbackStore
from dmsa.gradient.integrated import IntegratedRSI
from dmsa.memory import CodingMemory
from tests.console_rsi_support import SCOPE, activate_version, seed_rsi
from tests.console_support import build_store, make_client_for


def test_policy_reports_memory_default_without_activation(tmp_path: Path) -> None:
    """未激活任何策略时回显记忆库默认策略。"""
    database = tmp_path / "memory.sqlite"
    seed_rsi(database)
    client = make_client_for(rsi_read, database, tmp_path)

    body = client.get("/api/rsi/policy", params={"scope": SCOPE}).json()

    assert body["source"] == "memory_default"
    assert body["available"] is True
    assert body["policy"]["neighbor_window"] == 1
    assert body["fields"] == sorted(body["policy"])


def test_policy_reports_active_version(tmp_path: Path) -> None:
    """已激活版本时策略来源是 active。"""
    database = tmp_path / "memory.sqlite"
    seed_rsi(database)
    activate_version(database, SCOPE, "v-stored", {"neighbor_window": 4})
    client = make_client_for(rsi_read, database, tmp_path)

    body = client.get("/api/rsi/policy", params={"scope": SCOPE}).json()

    assert body["source"] == "active"
    assert body["version"] == "v-stored"
    assert body["policy"] == {"neighbor_window": 4}


def test_policy_requires_scope(tmp_path: Path) -> None:
    """空白 scope 返回 400，而不是回退到全库。"""
    database = tmp_path / "memory.sqlite"
    seed_rsi(database)
    client = make_client_for(rsi_read, database, tmp_path)

    response = client.get("/api/rsi/policy", params={"scope": "  "})

    assert response.status_code == 400
    assert "scope" in response.json()["detail"]


def test_policy_degrades_without_rsi_tables(tmp_path: Path) -> None:
    """没有闭环表的旧库如实标记不可用，不抛 500。"""
    database = build_store(tmp_path / "memory.sqlite")
    client = make_client_for(rsi_read, database, tmp_path)

    body = client.get("/api/rsi/policy", params={"scope": SCOPE}).json()

    assert body["available"] is False
    assert body["source"] == "memory_default"


def test_events_return_audit_payloads(tmp_path: Path) -> None:
    """事件按倒序返回，payload 已解析成对象。"""
    database = tmp_path / "memory.sqlite"
    seed_rsi(database)
    client = make_client_for(rsi_read, database, tmp_path)

    body = client.get("/api/rsi/events", params={"scope": SCOPE}).json()

    assert body["available"] is True
    assert body["items"][0]["kind"] == "seed"
    assert body["items"][0]["payload"] == {"seeded": True}


def test_events_can_list_every_scope(tmp_path: Path) -> None:
    """scope 为空时列出全部 scope 的事件。"""
    database = tmp_path / "memory.sqlite"
    seed_rsi(database)
    client = make_client_for(rsi_read, database, tmp_path)

    body = client.get("/api/rsi/events").json()

    assert body["scope"] == ""
    assert body["total"] >= 1


def test_events_reject_non_positive_limit(tmp_path: Path) -> None:
    """非法 limit 返回 400。"""
    database = tmp_path / "memory.sqlite"
    seed_rsi(database)
    client = make_client_for(rsi_read, database, tmp_path)

    response = client.get("/api/rsi/events", params={"limit": 0})

    assert response.status_code == 400
    assert "limit" in response.json()["detail"]


def test_trace_detail_returns_evidence_and_task_result(tmp_path: Path) -> None:
    """详情包含命中证据预览与对应任务结果。"""
    database = tmp_path / "memory.sqlite"
    info = seed_rsi(database)
    client = make_client_for(rsi_read, database, tmp_path)

    body = client.get(f"/api/rsi/traces/{info['traces'][0]}", params={"scope": SCOPE}).json()

    assert body["trace_id"] == info["traces"][0]
    assert body["evidence"][0]["id"] == info["relevant"]
    assert body["task_result"][0]["task_id"] == "task-0"
    assert body["task_result"][0]["outcome"] == "failure"


def test_trace_detail_rejects_unknown_trace(tmp_path: Path) -> None:
    """未知轨迹返回 400。"""
    database = tmp_path / "memory.sqlite"
    seed_rsi(database)
    client = make_client_for(rsi_read, database, tmp_path)

    response = client.get("/api/rsi/traces/deadbeef", params={"scope": SCOPE})

    assert response.status_code == 400
    assert "unknown scoped trace" in response.json()["detail"]


def test_trace_detail_requires_scope(tmp_path: Path) -> None:
    """缺少 scope 时拒绝跨 scope 读取轨迹。"""
    database = tmp_path / "memory.sqlite"
    info = seed_rsi(database)
    client = make_client_for(rsi_read, database, tmp_path)

    response = client.get(f"/api/rsi/traces/{info['traces'][0]}")

    assert response.status_code == 400


def test_trace_detail_rejects_blank_trace_id(tmp_path: Path) -> None:
    """空白 trace_id 在服务层直接报错（路由层不会匹配空路径段）。"""
    database = tmp_path / "memory.sqlite"
    seed_rsi(database)

    with pytest.raises(ConsoleError):
        rsi_service.trace_detail(database, SCOPE, "   ")


def test_trace_detail_without_hits_returns_empty_evidence(tmp_path: Path) -> None:
    """没有命中的轨迹返回空证据预览，而不是报错。"""
    database = tmp_path / "memory.sqlite"
    seed_rsi(database)
    memory = CodingMemory(database)
    try:
        trace_id = IntegratedRSI(memory).search(
            "zzzz-no-such-token", SCOPE, 5, task_id="task-empty", dense=False
        )["trace_id"]
    finally:
        memory.close()
    client = make_client_for(rsi_read, database, tmp_path)

    body = client.get(f"/api/rsi/traces/{trace_id}", params={"scope": SCOPE}).json()

    assert body["hits"] == []
    assert body["evidence"] == []


def test_diagnostics_report_repeated_failures(tmp_path: Path) -> None:
    """跨任务重复失败进入提案诊断。"""
    database = tmp_path / "memory.sqlite"
    seed_rsi(database)
    client = make_client_for(rsi_read, database, tmp_path)

    body = client.get("/api/rsi/diagnostics", params={"scope": SCOPE}).json()

    assert body["labeled_traces"] == 2
    assert body["feedback"]["missing_context"] == {"failures": 2, "success": 0}
    assert body["diagnoses"][0]["kind"] == "missing_context"
    assert body["diagnoses"][0]["slices"] == 2


def test_diagnostics_are_empty_for_other_scope(tmp_path: Path) -> None:
    """没有反馈的 scope 返回空诊断而不是报错。"""
    database = tmp_path / "memory.sqlite"
    seed_rsi(database)
    client = make_client_for(rsi_read, database, tmp_path)

    body = client.get("/api/rsi/diagnostics", params={"scope": "repo-b"}).json()

    assert body["diagnoses"] == []
    assert body["labeled_traces"] == 0


def test_diagnostics_count_success_counterexamples(tmp_path: Path) -> None:
    """同一失败类型下的成功反馈计入反例，而不是被丢掉。"""
    database = tmp_path / "memory.sqlite"
    info = seed_rsi(database)
    store = RetrievalFeedbackStore(database)
    try:
        store.feedback(SCOPE, info["traces"][2], "success", "missing_context", [info["relevant"]])
    finally:
        store.close()
    client = make_client_for(rsi_read, database, tmp_path)

    body = client.get("/api/rsi/diagnostics", params={"scope": SCOPE}).json()

    assert body["labeled_traces"] == 3
    assert body["feedback"]["missing_context"] == {"failures": 2, "success": 1}


def test_diagnostics_require_scope(tmp_path: Path) -> None:
    """空白 scope 返回 400。"""
    database = tmp_path / "memory.sqlite"
    seed_rsi(database)
    client = make_client_for(rsi_read, database, tmp_path)

    assert client.get("/api/rsi/diagnostics").status_code == 400


def test_task_results_report_outcomes(tmp_path: Path) -> None:
    """任务结果按 scope 汇总成功失败计数。"""
    database = tmp_path / "memory.sqlite"
    seed_rsi(database)
    client = make_client_for(rsi_read, database, tmp_path)

    body = client.get("/api/rsi/task-results", params={"scope": SCOPE}).json()

    assert body["total"] == 2
    assert body["summary"] == {"total": 2, "success": 0, "failure": 2}
    assert body["items"][0]["files_changed"] == []


def test_task_results_are_empty_for_unknown_scope(tmp_path: Path) -> None:
    """未知 scope 返回空列表。"""
    database = tmp_path / "memory.sqlite"
    seed_rsi(database)
    client = make_client_for(rsi_read, database, tmp_path)

    body = client.get("/api/rsi/task-results", params={"scope": "repo-b"}).json()

    assert body["items"] == []
    assert body["summary"]["total"] == 0


def test_task_results_require_scope(tmp_path: Path) -> None:
    """空白 scope 返回 400。"""
    database = tmp_path / "memory.sqlite"
    seed_rsi(database)
    client = make_client_for(rsi_read, database, tmp_path)

    assert client.get("/api/rsi/task-results").status_code == 400


def test_read_endpoints_require_token(tmp_path: Path) -> None:
    """配置令牌后，缺少凭据的只读请求返回 401。"""
    database = tmp_path / "memory.sqlite"
    seed_rsi(database)
    client = make_client_for(rsi_read, database, tmp_path, token="secret")

    assert client.get("/api/rsi/policy", params={"scope": SCOPE}).status_code == 401
    authorized = client.get(
        "/api/rsi/policy", params={"scope": SCOPE}, headers={"x-api-key": "secret"}
    )
    assert authorized.status_code == 200


@pytest.mark.parametrize("endpoint", ["/api/rsi/policy", "/api/rsi/events"])
def test_read_endpoints_are_json_serializable(tmp_path: Path, endpoint: str) -> None:
    """响应可直接序列化，不含 Path、Row 或元组。"""
    database = tmp_path / "memory.sqlite"
    seed_rsi(database)
    client = make_client_for(rsi_read, database, tmp_path)

    payload = client.get(endpoint, params={"scope": SCOPE}).json()

    assert json.dumps(payload)
