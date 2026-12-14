"""RSI 控制台写接口：显式反馈、回滚与后台进化/提案器比较。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from dmsa.console.api import rsi_write
from tests.console_rsi_support import (
    SCOPE,
    active_rows,
    read_events,
    seed_rsi,
    store_version,
)
from tests.console_support import make_client_for, wait_for_status


def _feedback_body(info: dict[str, Any], trace_id: str) -> dict[str, Any]:
    """构造一条合法的显式反馈请求体。"""
    return {
        "scope": SCOPE,
        "trace_id": trace_id,
        "outcome": "failure",
        "kind": "missing_context",
        "relevant_ids": [info["relevant"]],
        "labeled_by": "reviewer-1",
    }


def test_feedback_records_explicit_label_and_labeled_by(tmp_path: Path) -> None:
    """反馈写入标签并把标注人留痕到审计事件。"""
    database = tmp_path / "memory.sqlite"
    info = seed_rsi(database)
    client = make_client_for(rsi_write, database, tmp_path, allow_writes=True)

    body = client.post("/api/rsi/feedback", json=_feedback_body(info, info["traces"][2])).json()

    assert body["stored"] is True
    assert body["labeled_by"] == "reviewer-1"
    assert body["relevant_ids"] == [info["relevant"]]
    events = [json.loads(row["payload"]) for row in read_events(database)]
    assert events[-1]["labeled_by"] == "reviewer-1"
    assert events[-1]["trace_id"] == info["traces"][2]


def test_feedback_requires_explicit_relevant_ids(tmp_path: Path) -> None:
    """缺少 relevant_ids 时拒绝写入，绝不自动补全标签。"""
    database = tmp_path / "memory.sqlite"
    info = seed_rsi(database)
    client = make_client_for(rsi_write, database, tmp_path, allow_writes=True)
    body = _feedback_body(info, info["traces"][2])
    del body["relevant_ids"]

    response = client.post("/api/rsi/feedback", json=body)

    assert response.status_code == 400
    assert "relevant_ids" in response.json()["detail"]


def test_feedback_rejects_unknown_evidence(tmp_path: Path) -> None:
    """指向不存在证据的标签被拒绝。"""
    database = tmp_path / "memory.sqlite"
    info = seed_rsi(database)
    client = make_client_for(rsi_write, database, tmp_path, allow_writes=True)
    body = _feedback_body(info, info["traces"][2])
    body["relevant_ids"] = ["not-a-chunk"]

    response = client.post("/api/rsi/feedback", json=body)

    assert response.status_code == 400


def test_feedback_is_idempotent_for_identical_label(tmp_path: Path) -> None:
    """重复提交同一标签返回 stored=false，不产生冲突。"""
    database = tmp_path / "memory.sqlite"
    info = seed_rsi(database)
    client = make_client_for(rsi_write, database, tmp_path, allow_writes=True)
    payload = _feedback_body(info, info["traces"][2])
    assert client.post("/api/rsi/feedback", json=payload).json()["stored"] is True

    again = client.post("/api/rsi/feedback", json=payload).json()

    assert again["stored"] is False


def test_feedback_forbidden_without_writes(tmp_path: Path) -> None:
    """未开启写能力时返回 403。"""
    database = tmp_path / "memory.sqlite"
    info = seed_rsi(database)
    client = make_client_for(rsi_write, database, tmp_path)

    response = client.post("/api/rsi/feedback", json=_feedback_body(info, info["traces"][2]))

    assert response.status_code == 403
    assert "writes" in response.json()["detail"]


def test_rollback_switches_active_version(tmp_path: Path) -> None:
    """回滚把活动版本切到已存储版本。"""
    database = tmp_path / "memory.sqlite"
    seed_rsi(database)
    store_version(database, SCOPE, "v-stored", {"neighbor_window": 4})
    client = make_client_for(rsi_write, database, tmp_path, allow_writes=True)

    body = client.post("/api/rsi/rollback", json={"scope": SCOPE, "version": "v-stored"}).json()

    assert body["rolled_back"] is True
    assert active_rows(database) == [(SCOPE, "v-stored")]


def test_rollback_rejects_unknown_version(tmp_path: Path) -> None:
    """未知版本返回 400，且不写 rsi_active。"""
    database = tmp_path / "memory.sqlite"
    seed_rsi(database)
    client = make_client_for(rsi_write, database, tmp_path, allow_writes=True)

    response = client.post("/api/rsi/rollback", json={"scope": SCOPE, "version": "nope"})

    assert response.status_code == 400
    assert active_rows(database) == []


def test_rollback_forbidden_without_writes(tmp_path: Path) -> None:
    """未开启写能力时返回 403。"""
    database = tmp_path / "memory.sqlite"
    seed_rsi(database)
    store_version(database, SCOPE, "v-stored", {"neighbor_window": 4})
    client = make_client_for(rsi_write, database, tmp_path)

    response = client.post("/api/rsi/rollback", json={"scope": SCOPE, "version": "v-stored"})

    assert response.status_code == 403


def test_evolve_runs_as_background_job(tmp_path: Path) -> None:
    """进化在后台任务里执行，接口立即返回任务快照。"""
    database = tmp_path / "memory.sqlite"
    seed_rsi(database)
    client = make_client_for(rsi_write, database, tmp_path, allow_writes=True, allow_jobs=True)

    snapshot = client.post("/api/rsi/evolve", json={"scope": SCOPE}).json()

    assert snapshot["kind"] == "callable"
    assert snapshot["name"] == f"rsi-evolve:{SCOPE}"
    final = wait_for_status(client.app.state.console.jobs(), snapshot["job_id"])
    assert final["status"] in {"succeeded", "failed"}


def test_evolve_requires_scope(tmp_path: Path) -> None:
    """缺少 scope 返回 400。"""
    database = tmp_path / "memory.sqlite"
    seed_rsi(database)
    client = make_client_for(rsi_write, database, tmp_path, allow_jobs=True)

    assert client.post("/api/rsi/evolve", json={}).status_code == 400


def test_evolve_forbidden_without_jobs(tmp_path: Path) -> None:
    """未开启任务能力时返回 403。"""
    database = tmp_path / "memory.sqlite"
    seed_rsi(database)
    client = make_client_for(rsi_write, database, tmp_path, allow_writes=True)

    response = client.post("/api/rsi/evolve", json={"scope": SCOPE})

    assert response.status_code == 403
    assert "jobs" in response.json()["detail"]


def test_meta_compare_skips_model_proposer_without_authorization(tmp_path: Path) -> None:
    """未请求模型提案时，模型臂被记为 unavailable，不发起任何模型调用。"""
    database = tmp_path / "memory.sqlite"
    seed_rsi(database)
    client = make_client_for(rsi_write, database, tmp_path, allow_writes=True, allow_jobs=True)

    snapshot = client.post("/api/rsi/meta-compare", json={"scope": SCOPE}).json()
    final = wait_for_status(client.app.state.console.jobs(), snapshot["job_id"])

    assert final["status"] == "succeeded"
    outcomes = {item["name"]: item for item in final["result"]["outcomes"]}
    assert outcomes["model_assisted"]["status"] == "unavailable"
    assert outcomes["deterministic"]["replays"] >= 1


def test_meta_compare_requires_model_capability(tmp_path: Path) -> None:
    """请求模型提案但未开启模型能力时返回 403。"""
    database = tmp_path / "memory.sqlite"
    seed_rsi(database)
    client = make_client_for(rsi_write, database, tmp_path, allow_writes=True, allow_jobs=True)

    response = client.post("/api/rsi/meta-compare", json={"scope": SCOPE, "models": True})

    assert response.status_code == 403
    assert "models" in response.json()["detail"]


def test_meta_compare_rejects_too_small_budget(tmp_path: Path) -> None:
    """预算不足以给每个提案器一次回放时返回 400。"""
    database = tmp_path / "memory.sqlite"
    seed_rsi(database)
    client = make_client_for(rsi_write, database, tmp_path, allow_writes=True, allow_jobs=True)

    response = client.post("/api/rsi/meta-compare", json={"scope": SCOPE, "budget_replays": 1})

    assert response.status_code == 400
    assert "budget_replays" in response.json()["detail"]


def test_meta_compare_forbidden_without_jobs(tmp_path: Path) -> None:
    """未开启任务能力时返回 403。"""
    database = tmp_path / "memory.sqlite"
    seed_rsi(database)
    client = make_client_for(rsi_write, database, tmp_path, allow_writes=True)

    assert client.post("/api/rsi/meta-compare", json={"scope": SCOPE}).status_code == 403
