"""复合作用域键（``user#repo``）在 RSI 与训练接口上的端到端行为。

``/api/facets`` 直接给出库内分区键，而 ``rsi_traces.scope`` 存的是记忆层
``user_id``、仓库子域单独落在 ``repo`` 列，因此这些接口必须先拆键再查表，
否则把分区键原样回传会命中不到任何行（或触发 ``user_id must not contain '#'``）。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from dmsa.console.api import rsi_read, search_advanced, training_labeling, training_sandbox
from dmsa.gradient.feedback import RetrievalFeedbackStore
from dmsa.gradient.integrated import IntegratedRSI
from dmsa.memory import CodingMemory, SourceMessage
from tests.console_rsi_support import read_events
from tests.console_support import make_client_for

SCOPE_USER = "demo"
SCOPE_REPO = "sub"
PARTITION = f"{SCOPE_USER}#{SCOPE_REPO}"
RUN_ID = "composite-run"


def seed_composite(path: Path) -> dict[str, Any]:
    """建库并在 ``demo#sub`` 分区写入一条带标签轨迹与一条未标注轨迹。"""
    memory = CodingMemory(path)
    try:
        memory.add(
            "req-composite",
            SCOPE_USER,
            "session-composite",
            [
                SourceMessage(
                    "assistant",
                    "Bug: cache returns stale data in src/cache.py\n"
                    "Root cause: revision is not incremented\n"
                    "Fix: update revision in CacheStore",
                    timestamp=1_700_000_000,
                )
            ],
            repo=SCOPE_REPO,
        )
        relevant = memory.search("cache", SCOPE_USER, 5, repo=SCOPE_REPO)[0].id
        rsi = IntegratedRSI(memory)
        store = RetrievalFeedbackStore(path)
        try:
            labeled = rsi.search("cache", SCOPE_USER, 5, task_id="task-0", repo=SCOPE_REPO)[
                "trace_id"
            ]
            store.feedback(SCOPE_USER, labeled, "failure", "missing_context", [relevant])
            open_trace = rsi.search("cache", SCOPE_USER, 5, task_id="task-open", repo=SCOPE_REPO)[
                "trace_id"
            ]
        finally:
            store.close()
    finally:
        memory.close()
    return {"relevant": relevant, "trace_id": labeled, "open_trace": open_trace}


def _write_artifact(root: Path) -> None:
    """写入一个带 ``query`` 字段的最小评测产物。"""
    results = root / "benchmarks" / "results"
    results.mkdir(parents=True, exist_ok=True)
    payload = {
        "evaluation_type": "coding_local",
        "official_score": None,
        "metrics": {"evidence_recall": 0.5},
        "rows": [
            {
                "task_id": "bug-cache-001",
                "kind": "bug",
                "arm": "sparse",
                "query": "cache stale revision",
            }
        ],
    }
    (results / f"{RUN_ID}.json").write_text(json.dumps(payload), encoding="utf-8")


def test_traces_accept_partition_key(tmp_path: Path) -> None:
    """分区键命中该仓库子域的轨迹，并回显调用方传入的 scope。"""
    database = tmp_path / "memory.sqlite"
    info = seed_composite(database)
    client = make_client_for(rsi_read, database, tmp_path)

    body = client.get("/api/rsi/traces", params={"scope": PARTITION}).json()

    assert body["scope"] == PARTITION
    assert body["total"] == 2
    labeled = next(item for item in body["items"] if item["trace_id"] == info["trace_id"])
    assert labeled["repo"] == SCOPE_REPO
    assert labeled["relevant_ids"] == [info["relevant"]]


def test_traces_partition_key_filters_other_repo(tmp_path: Path) -> None:
    """同用户不同仓库子域不会互相串轨迹。"""
    database = tmp_path / "memory.sqlite"
    seed_composite(database)
    client = make_client_for(rsi_read, database, tmp_path)

    other = client.get("/api/rsi/traces", params={"scope": f"{SCOPE_USER}#other"}).json()
    plain = client.get("/api/rsi/traces", params={"scope": SCOPE_USER}).json()

    assert other["total"] == 0
    assert other["items"] == []
    assert plain["total"] == 2


def test_trace_detail_accepts_partition_key(tmp_path: Path) -> None:
    """详情接口按分区键定位轨迹，其他子域一律拒绝。"""
    database = tmp_path / "memory.sqlite"
    info = seed_composite(database)
    client = make_client_for(rsi_read, database, tmp_path)

    body = client.get(f"/api/rsi/traces/{info['trace_id']}", params={"scope": PARTITION}).json()
    rejected = client.get(
        f"/api/rsi/traces/{info['trace_id']}", params={"scope": f"{SCOPE_USER}#other"}
    )

    assert body["trace_id"] == info["trace_id"]
    assert body["evidence"][0]["id"] == info["relevant"]
    assert rejected.status_code == 400
    assert "unknown scoped trace" in rejected.json()["detail"]


def test_labels_accept_partition_key(tmp_path: Path) -> None:
    """标签写入按 user_id 落库，证据校验落在真实分区上。"""
    database = tmp_path / "memory.sqlite"
    info = seed_composite(database)
    client = make_client_for(training_labeling, database, tmp_path, allow_writes=True)

    body = client.post(
        "/api/training/labels",
        json={
            "scope": PARTITION,
            "trace_id": info["open_trace"],
            "outcome": "failure",
            "kind": "missing_context",
            "relevant_ids": [info["relevant"]],
            "labeled_by": "annotator-9",
        },
    ).json()

    assert body["stored"] is True
    assert body["scope"] == PARTITION
    assert body["relevant_ids"] == [info["relevant"]]
    events = [json.loads(row["payload"]) for row in read_events(database)]
    assert events[-1]["labeled_by"] == "annotator-9"


def test_labels_reject_evidence_from_other_partition(tmp_path: Path) -> None:
    """标签指向其他分区的证据时被拒绝，不会写进当前分区。"""
    database = tmp_path / "memory.sqlite"
    info = seed_composite(database)
    other = CodingMemory(database)
    try:
        other.add(
            "req-other",
            SCOPE_USER,
            "session-other",
            [SourceMessage("user", "Feature: export cache snapshot", timestamp=1_710_000_000)],
            repo="other",
        )
        foreign = other.search("export", SCOPE_USER, 5, repo="other")[0].id
    finally:
        other.close()
    client = make_client_for(training_labeling, database, tmp_path, allow_writes=True)

    response = client.post(
        "/api/training/labels",
        json={
            "scope": PARTITION,
            "trace_id": info["trace_id"],
            "outcome": "failure",
            "kind": "missing_context",
            "relevant_ids": [foreign],
            "labeled_by": "annotator-9",
        },
    )

    assert response.status_code == 400


def test_cases_accept_partition_key(tmp_path: Path) -> None:
    """标注样本的 user_id 是完整分区键，可直接交给回放。"""
    database = tmp_path / "memory.sqlite"
    info = seed_composite(database)
    client = make_client_for(training_labeling, database, tmp_path)

    body = client.get("/api/training/cases", params={"scope": PARTITION}).json()

    assert body["scope"] == PARTITION
    assert body["total"] == 1
    assert body["items"][0]["user_id"] == PARTITION
    assert body["items"][0]["repo"] == SCOPE_REPO
    assert body["items"][0]["relevant_ids"] == [info["relevant"]]


def test_import_eval_case_accepts_partition_key(tmp_path: Path) -> None:
    """导入的轨迹落在这一个分区里，事件载荷记录分区键与查询摘要。"""
    database = tmp_path / "memory.sqlite"
    seed_composite(database)
    _write_artifact(tmp_path)
    writer = make_client_for(training_labeling, database, tmp_path, allow_writes=True)
    reader = make_client_for(rsi_read, database, tmp_path)

    body = writer.post(
        "/api/training/import-eval-case",
        json={"run_id": RUN_ID, "scope": PARTITION, "row_index": 0},
    ).json()
    traces = reader.get("/api/rsi/traces", params={"scope": PARTITION}).json()

    assert body["scope"] == PARTITION
    assert body["query"] == "cache stale revision"
    assert body["needs_label"] is True
    assert traces["total"] == 3
    imported = next(item for item in traces["items"] if item["trace_id"] == body["trace_id"])
    assert imported["repo"] == SCOPE_REPO
    assert imported["task_id"] == f"eval:{RUN_ID}:bug-cache-001"
    assert imported["labeled"] is False
    events = [json.loads(row["payload"]) for row in read_events(database)]
    imported_event = next(row for row in events if row.get("trace_id") == body["trace_id"])
    assert imported_event["scope"] == PARTITION
    assert "cache stale revision" not in json.dumps(imported_event)


def test_search_rsi_accepts_partition_key(tmp_path: Path) -> None:
    """检索接口应把分区键拆成 user_id 与 repo 再交给记忆层。"""
    database = tmp_path / "memory.sqlite"
    seed_composite(database)
    client = make_client_for(search_advanced, database, tmp_path)

    response = client.post("/api/search/rsi", json={"query": "cache", "scope": PARTITION})

    assert response.status_code == 200
    assert response.json()["repo"] == SCOPE_REPO
    assert response.json()["trace_id"]


def test_sandbox_accepts_partition_key(tmp_path: Path) -> None:
    """沙箱应按分区键找到该子域的标注样本。"""
    database = tmp_path / "memory.sqlite"
    seed_composite(database)
    client = make_client_for(training_sandbox, database, tmp_path)

    response = client.post(
        "/api/training/sandbox",
        json={"scope": PARTITION, "policy_overrides": {"neighbor_window": 2}},
    )

    assert response.status_code == 200
    assert response.json()["cases"] == 1
    assert response.json()["activated"] is False
