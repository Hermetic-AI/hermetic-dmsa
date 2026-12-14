"""训练工作台接口：只读策略沙箱回放与门禁结论。"""

from __future__ import annotations

import json
from pathlib import Path

from dmsa.console.api import training_sandbox
from tests.console_rsi_support import SCOPE, activate_version, active_rows, seed_rsi
from tests.console_support import make_client_for


def test_sandbox_returns_verdict_without_activating(tmp_path: Path) -> None:
    """沙箱给出回放报告与门禁结论，且 rsi_active 完全不变。"""
    database = tmp_path / "memory.sqlite"
    seed_rsi(database)
    activate_version(database, SCOPE, "v-stored", {"neighbor_window": 2})
    before = active_rows(database)
    client = make_client_for(training_sandbox, database, tmp_path)

    body = client.post(
        "/api/training/sandbox",
        json={"scope": SCOPE, "policy_overrides": {"neighbor_window": 3}},
    ).json()

    assert body["activated"] is False
    assert isinstance(body["accepted"], bool)
    assert body["cases"] == 2
    assert body["report"]["top_k"] == 100
    assert body["policy"]["neighbor_window"] == 3
    assert active_rows(database) == before == [(SCOPE, "v-stored")]


def test_sandbox_rejects_unknown_policy_field(tmp_path: Path) -> None:
    """未知策略字段返回 400。"""
    database = tmp_path / "memory.sqlite"
    seed_rsi(database)
    client = make_client_for(training_sandbox, database, tmp_path)

    response = client.post(
        "/api/training/sandbox", json={"scope": SCOPE, "policy_overrides": {"nope": 1}}
    )

    assert response.status_code == 400
    assert "unknown policy fields" in response.json()["detail"]


def test_sandbox_rejects_budget_override(tmp_path: Path) -> None:
    """改动回放预算字段被拒绝，保证配对可比。"""
    database = tmp_path / "memory.sqlite"
    seed_rsi(database)
    client = make_client_for(training_sandbox, database, tmp_path)

    response = client.post(
        "/api/training/sandbox",
        json={"scope": SCOPE, "policy_overrides": {"max_chars": 4096}},
    )

    assert response.status_code == 400
    assert "baseline replay budget" in response.json()["detail"]


def test_sandbox_requires_labeled_cases(tmp_path: Path) -> None:
    """没有标注样本的 scope 返回 400，而不是伪造样本。"""
    database = tmp_path / "memory.sqlite"
    seed_rsi(database)
    client = make_client_for(training_sandbox, database, tmp_path)

    response = client.post(
        "/api/training/sandbox",
        json={"scope": "repo-b", "policy_overrides": {"neighbor_window": 2}},
    )

    assert response.status_code == 400
    assert "no labeled replay cases" in response.json()["detail"]


def test_sandbox_rejects_invalid_top_k(tmp_path: Path) -> None:
    """越界 top_k 返回 400。"""
    database = tmp_path / "memory.sqlite"
    seed_rsi(database)
    client = make_client_for(training_sandbox, database, tmp_path)

    response = client.post(
        "/api/training/sandbox",
        json={"scope": SCOPE, "policy_overrides": {"neighbor_window": 2}, "top_k": 0},
    )

    assert response.status_code == 400
    assert "top_k" in response.json()["detail"]


def test_sandbox_is_json_serializable(tmp_path: Path) -> None:
    """沙箱响应可直接序列化。"""
    database = tmp_path / "memory.sqlite"
    seed_rsi(database)
    client = make_client_for(training_sandbox, database, tmp_path)

    payload = client.post(
        "/api/training/sandbox",
        json={"scope": SCOPE, "policy_overrides": {"neighbor_window": 2}},
    ).json()

    assert json.dumps(payload)
