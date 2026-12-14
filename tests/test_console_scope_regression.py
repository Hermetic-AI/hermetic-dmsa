"""复合分区键回归：任何接口都不得再回 ``user_id must not contain '#'``。

用完整应用（全部路由 + 审计中间件）挂载 ``demo#sub`` 分区库，逐个探测会落到
记忆层、stdio MCP 载荷构造器或 ``rsi_*`` 表的接口，确认分区键都被拆开使用。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from dmsa.gradient.feedback import RetrievalFeedbackStore
from dmsa.gradient.integrated import IntegratedRSI
from dmsa.memory import CodingMemory, SourceMessage
from tests.console_rsi_support import store_version
from tests.console_support import make_client, wait_for_status

USER = "demo"
REPO = "sub"
PARTITION = f"{USER}#{REPO}"
VERSION = "v-stored"
SEPARATOR_ERROR = "must not contain"
_BODY = (
    "Bug: cache returns stale data in src/cache.py\n"
    "Root cause: revision is not incremented\n"
    "Fix: update revision in CacheStore\npytest: 3 passed"
)
_PROCEDURE = (
    "# Cache export\n1. open the store\n2. call export_cache\n"
    "Verification: pytest tests/test_cache.py"
)
_IMPORT_BODY = "Bug: import path missing\nRoot cause: wrong module\npytest: 1 passed"
_GET_PROBES: list[tuple[str, dict[str, Any]]] = [
    ("/api/facets", {}),
    ("/api/governance/trust", {"scope": PARTITION}),
    ("/api/governance/effectiveness", {"scope": PARTITION}),
    ("/api/conflicts", {"scope": PARTITION}),
    ("/api/procedures", {"scope": PARTITION}),
    ("/api/consolidations", {"scope": PARTITION}),
    ("/api/transfers", {"scope": PARTITION}),
    ("/api/graph", {"scope": PARTITION}),
    ("/api/rsi/policy", {"scope": PARTITION}),
    ("/api/rsi/events", {"scope": PARTITION}),
    ("/api/rsi/traces", {"scope": PARTITION}),
    ("/api/rsi/diagnostics", {"scope": PARTITION}),
    ("/api/rsi/task-results", {"scope": PARTITION}),
    ("/api/training/cases", {"scope": PARTITION}),
]
_POST_PROBES: list[tuple[str, dict[str, Any]]] = [
    ("/api/search/sparse", {"query": "cache stale", "scope": PARTITION}),
    ("/api/search/explain", {"query": "cache stale", "scope": PARTITION}),
    ("/api/search/hybrid", {"query": "cache stale", "scope": PARTITION}),
    ("/api/search/as-of", {"query": "cache", "scope": PARTITION, "as_of_revision": 1}),
    ("/api/search/rsi", {"query": "cache stale", "scope": PARTITION}),
    (
        "/api/training/sandbox",
        {"scope": PARTITION, "policy_overrides": {"neighbor_window": 2}},
    ),
    ("/api/governance/forget", {"scope": PARTITION, "floor": 1.0, "min_age_days": 0}),
    ("/api/governance/restore", {"scope": PARTITION, "chunk_ids": ["missing"]}),
    (
        "/api/procedures",
        {"scope": PARTITION, "request_id": "probe-proc", "session_id": "s", "content": _PROCEDURE},
    ),
    ("/api/consolidate", {"scope": PARTITION, "min_group": 2}),
    (
        "/api/transfer",
        {"scope": PARTITION, "source_repo": REPO, "target_repo": "moved"},
    ),
    (
        "/api/memories",
        {
            "scope": PARTITION,
            "request_id": "probe-mem",
            "session_id": "s",
            "content": "Bug: retry loop never backs off\nRoot cause: fixed delay\npytest: 2 passed",
        },
    ),
    (
        "/api/memories/import",
        {
            "jsonl": json.dumps(
                {
                    "scope": PARTITION,
                    "request_id": "probe-import",
                    "session_id": "s",
                    "content": _IMPORT_BODY,
                }
            )
        },
    ),
    ("/api/reindex", {"scope": PARTITION}),
    ("/api/snapshot", {"scope": PARTITION, "root": "."}),
    ("/api/rsi/rollback", {"scope": PARTITION, "version": VERSION}),
]


def _seed(path: Path) -> dict[str, Any]:
    """写入 ``demo#sub`` 分区、冲突、流程与一条带标签轨迹。"""
    memory = CodingMemory(path)
    try:
        for request_id, session_id, author, moment in (
            ("req-a", "s1", "alice", 1_700_000_000),
            ("req-b", "s2", "bob", 1_700_010_000),
        ):
            memory.add_guarded(
                request_id,
                USER,
                session_id,
                [SourceMessage("assistant", _BODY, timestamp=moment)],
                repo=REPO,
                author=author,
            )
        memory.add_procedure(
            "req-p", USER, "sp", [SourceMessage("assistant", _PROCEDURE)], repo=REPO
        )
        relevant = memory.search("cache", USER, 5, repo=REPO)[0].id
        rsi = IntegratedRSI(memory)
        store = RetrievalFeedbackStore(path)
        try:
            trace_id = rsi.search("cache", USER, 5, task_id="task-0", repo=REPO)["trace_id"]
            store.feedback(USER, trace_id, "failure", "missing_context", [relevant])
            open_trace = rsi.search("cache", USER, 5, task_id="task-open", repo=REPO)["trace_id"]
        finally:
            store.close()
    finally:
        memory.close()
    store_version(path, USER, VERSION, {"neighbor_window": 4})
    return {"relevant": relevant, "trace_id": trace_id, "open_trace": open_trace}


def _client(tmp_path: Path) -> tuple[TestClient, dict[str, Any]]:
    """构造完整应用客户端与夹具信息。"""
    database = tmp_path / "memory.sqlite"
    info = _seed(database)
    (tmp_path / "sample.py").write_text("def run():\n    return 1\n", encoding="utf-8")
    return make_client(database, tmp_path, allow_writes=True, allow_jobs=True), info


def test_read_probes_never_report_separator_error(tmp_path: Path) -> None:
    """只读探测全部成功，且没有任何接口把分区键原样回传记忆层。"""
    client, _info = _client(tmp_path)

    for path, params in _GET_PROBES:
        response = client.get(path, params=params)
        assert response.status_code == 200, f"{path} -> {response.status_code}"
        assert SEPARATOR_ERROR not in response.text, path


@pytest.mark.parametrize(("path", "body"), _POST_PROBES)
def test_write_probes_never_report_separator_error(
    tmp_path: Path, path: str, body: dict[str, Any]
) -> None:
    """写探测不得出现分隔符校验错误。"""
    client, _info = _client(tmp_path)

    response = client.post(path, json=body)

    assert SEPARATOR_ERROR not in response.text, path


def test_feedback_probe_accepts_partition_key(tmp_path: Path) -> None:
    """显式反馈按分区键落库，响应回显调用方传入的 scope。"""
    client, info = _client(tmp_path)

    response = client.post(
        "/api/rsi/feedback",
        json={
            "scope": PARTITION,
            "trace_id": info["open_trace"],
            "outcome": "failure",
            "kind": "missing_context",
            "relevant_ids": [info["relevant"]],
            "labeled_by": "probe",
        },
    )

    assert response.status_code == 200
    assert response.json()["scope"] == PARTITION
    assert SEPARATOR_ERROR not in response.text


def test_job_probes_never_report_separator_error(tmp_path: Path) -> None:
    """后台任务（进化与提案器比较）同样按拆开后的 user_id 执行。"""
    client, _info = _client(tmp_path)

    for path in ("/api/rsi/evolve", "/api/rsi/meta-compare"):
        snapshot = client.post(path, json={"scope": PARTITION}).json()
        final = wait_for_status(client.app.state.console.jobs(), snapshot["job_id"])
        assert SEPARATOR_ERROR not in json.dumps(final), path


def test_scope_delete_probe_accepts_partition_key(tmp_path: Path) -> None:
    """作用域删除按分区键清理，confirm 仍必须与 scope 完全一致。"""
    client, _info = _client(tmp_path)

    rejected = client.post("/api/scope/delete", json={"scope": PARTITION, "confirm": USER})
    accepted = client.post("/api/scope/delete", json={"scope": PARTITION, "confirm": PARTITION})

    assert rejected.status_code == 400
    assert accepted.status_code == 200
    assert accepted.json()["scope"] == PARTITION
    assert SEPARATOR_ERROR not in accepted.text
