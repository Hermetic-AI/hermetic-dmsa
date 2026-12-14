"""复合分区键（``user#repo``）在训练沙箱与 RSI 写接口上的端到端行为。

``rsi_*`` 表按记忆层 ``user_id`` 存放策略、轨迹与标签，仓库子域单独落在
``rsi_traces.repo``；沙箱与梯度层调用前必须先拆键，否则找不到标注样本或触发
``user_id must not contain '#'``。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from dmsa.console.api import rsi_write, training_sandbox
from dmsa.gradient.feedback import RetrievalFeedbackStore
from dmsa.gradient.integrated import IntegratedRSI
from dmsa.memory import CodingMemory, SourceMessage
from tests.console_rsi_support import active_rows, read_events, store_version
from tests.console_support import make_client_for, wait_for_status

USER = "demo"
REPO = "sub"
PARTITION = f"{USER}#{REPO}"
SEPARATOR_ERROR = "must not contain"
VERSION = "v-stored"
_BODY = (
    "Bug: cache returns stale data in src/cache.py\n"
    "Root cause: revision is not incremented\n"
    "Fix: update revision in CacheStore"
)


def seed_composite(path: Path) -> dict[str, Any]:
    """建库并在 ``demo#sub`` 分区写入两条带标签轨迹与一条未标注轨迹。"""
    memory = CodingMemory(path)
    try:
        memory.add(
            "req-composite",
            USER,
            "session-composite",
            [SourceMessage("assistant", _BODY, timestamp=1_700_000_000)],
            repo=REPO,
        )
        relevant = memory.search("cache", USER, 5, repo=REPO)[0].id
        rsi = IntegratedRSI(memory)
        store = RetrievalFeedbackStore(path)
        try:
            labeled: list[str] = []
            for index in range(2):
                trace_id = rsi.search("cache", USER, 5, task_id=f"task-{index}", repo=REPO)[
                    "trace_id"
                ]
                store.feedback(USER, trace_id, "failure", "missing_context", [relevant])
                labeled.append(trace_id)
            open_trace = rsi.search("cache", USER, 5, task_id="task-open", repo=REPO)["trace_id"]
        finally:
            store.close()
    finally:
        memory.close()
    return {"relevant": relevant, "trace_id": labeled[0], "open_trace": open_trace}


def _feedback_body(info: dict[str, Any], trace_id: str) -> dict[str, Any]:
    """构造一条合法的显式反馈请求体。"""
    return {
        "scope": PARTITION,
        "trace_id": trace_id,
        "outcome": "failure",
        "kind": "missing_context",
        "relevant_ids": [info["relevant"]],
        "labeled_by": "reviewer-1",
    }


def test_sandbox_accepts_partition_key(tmp_path: Path) -> None:
    """沙箱按分区键找到该子域的标注样本，且不激活任何策略。"""
    database = tmp_path / "memory.sqlite"
    seed_composite(database)
    client = make_client_for(training_sandbox, database, tmp_path)

    response = client.post(
        "/api/training/sandbox",
        json={"scope": PARTITION, "policy_overrides": {"neighbor_window": 2}},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["scope"] == PARTITION
    assert body["cases"] == 2
    assert body["activated"] is False
    assert active_rows(database) == []


def test_sandbox_accepts_plain_user_scope(tmp_path: Path) -> None:
    """不带仓库子域的普通作用域行为不变。"""
    database = tmp_path / "memory.sqlite"
    seed_composite(database)
    client = make_client_for(training_sandbox, database, tmp_path)

    response = client.post(
        "/api/training/sandbox",
        json={"scope": USER, "policy_overrides": {"neighbor_window": 2}},
    )

    assert response.status_code == 200
    assert response.json()["cases"] == 2


def test_sandbox_rejects_scope_starting_with_separator(tmp_path: Path) -> None:
    """以分隔符开头的键直接拒绝，而不是回落到全库样本。"""
    database = tmp_path / "memory.sqlite"
    seed_composite(database)
    client = make_client_for(training_sandbox, database, tmp_path)

    response = client.post(
        "/api/training/sandbox",
        json={"scope": f"#{REPO}", "policy_overrides": {"neighbor_window": 2}},
    )

    assert response.status_code == 400
    assert "must not start with" in response.json()["detail"]


def test_rollback_accepts_partition_key(tmp_path: Path) -> None:
    """回滚按 user_id 命中已存储版本，响应回显调用方传入的 scope。"""
    database = tmp_path / "memory.sqlite"
    seed_composite(database)
    store_version(database, USER, VERSION, {"neighbor_window": 4})
    client = make_client_for(rsi_write, database, tmp_path, allow_writes=True)

    body = client.post("/api/rsi/rollback", json={"scope": PARTITION, "version": VERSION}).json()

    assert body["scope"] == PARTITION
    assert body["rolled_back"] is True
    assert active_rows(database) == [(USER, VERSION)]


def test_rollback_rejects_unknown_version_for_partition_key(tmp_path: Path) -> None:
    """未知版本返回 400，且不写 rsi_active。"""
    database = tmp_path / "memory.sqlite"
    seed_composite(database)
    client = make_client_for(rsi_write, database, tmp_path, allow_writes=True)

    response = client.post("/api/rsi/rollback", json={"scope": PARTITION, "version": "nope"})

    assert response.status_code == 400
    assert SEPARATOR_ERROR not in response.text
    assert active_rows(database) == []


def test_evolve_runs_for_partition_key(tmp_path: Path) -> None:
    """进化任务按 user_id 执行，任务名回显调用方传入的 scope。"""
    database = tmp_path / "memory.sqlite"
    seed_composite(database)
    client = make_client_for(rsi_write, database, tmp_path, allow_writes=True, allow_jobs=True)

    snapshot = client.post("/api/rsi/evolve", json={"scope": PARTITION}).json()
    final = wait_for_status(client.app.state.console.jobs(), snapshot["job_id"])

    assert snapshot["name"] == f"rsi-evolve:{PARTITION}"
    assert final["status"] in {"succeeded", "failed"}
    assert SEPARATOR_ERROR not in json.dumps(final)


def test_meta_compare_runs_for_partition_key(tmp_path: Path) -> None:
    """提案器比较按 user_id 取回放样本，模型臂未授权时记为 unavailable。"""
    database = tmp_path / "memory.sqlite"
    seed_composite(database)
    client = make_client_for(rsi_write, database, tmp_path, allow_writes=True, allow_jobs=True)

    snapshot = client.post("/api/rsi/meta-compare", json={"scope": PARTITION}).json()
    final = wait_for_status(client.app.state.console.jobs(), snapshot["job_id"])

    assert snapshot["name"] == f"rsi-meta-compare:{PARTITION}"
    assert final["status"] == "succeeded"
    outcomes = {item["name"]: item for item in final["result"]["outcomes"]}
    assert outcomes["model_assisted"]["status"] == "unavailable"
    assert outcomes["deterministic"]["replays"] >= 1
    assert SEPARATOR_ERROR not in json.dumps(final)


def test_feedback_accepts_partition_key(tmp_path: Path) -> None:
    """反馈按 user_id 落库，响应回显分区键。"""
    database = tmp_path / "memory.sqlite"
    info = seed_composite(database)
    client = make_client_for(rsi_write, database, tmp_path, allow_writes=True)

    body = client.post("/api/rsi/feedback", json=_feedback_body(info, info["open_trace"])).json()

    assert body["stored"] is True
    assert body["scope"] == PARTITION
    assert body["relevant_ids"] == [info["relevant"]]
    events = [json.loads(row["payload"]) for row in read_events(database)]
    assert events[-1]["labeled_by"] == "reviewer-1"


def test_feedback_is_not_split_twice(tmp_path: Path) -> None:
    """重复提交同一标签仍然幂等，说明拆分只发生一次。"""
    database = tmp_path / "memory.sqlite"
    info = seed_composite(database)
    client = make_client_for(rsi_write, database, tmp_path, allow_writes=True)
    payload = _feedback_body(info, info["open_trace"])
    assert client.post("/api/rsi/feedback", json=payload).json()["stored"] is True

    again = client.post("/api/rsi/feedback", json=payload)

    assert again.status_code == 200
    assert again.json()["stored"] is False
    assert again.json()["scope"] == PARTITION
