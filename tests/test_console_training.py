"""训练工作台接口：标注样本列表与显式标签写入。"""

from __future__ import annotations

from pathlib import Path

from dmsa.console.api import training_labeling
from dmsa.gradient.feedback import RetrievalFeedbackStore
from tests.console_rsi_support import SCOPE, seed_rsi
from tests.console_support import build_store, make_client_for
from tests.console_training_support import _label_body


def test_cases_return_labeled_samples(tmp_path: Path) -> None:
    """样本带命中、标签与回放就绪标记。"""
    database = tmp_path / "memory.sqlite"
    info = seed_rsi(database)
    client = make_client_for(training_labeling, database, tmp_path)

    body = client.get("/api/training/cases", params={"scope": SCOPE}).json()

    assert body["total"] == 2
    assert body["replay_ready"] == 2
    assert body["items"][0]["relevant_ids"] == [info["relevant"]]
    assert body["items"][0]["user_id"] == SCOPE
    assert body["items"][0]["slice"] == "missing_context"


def test_cases_paginate(tmp_path: Path) -> None:
    """分页参数生效并返回统一信封。"""
    database = tmp_path / "memory.sqlite"
    seed_rsi(database)
    client = make_client_for(training_labeling, database, tmp_path)

    body = client.get(
        "/api/training/cases", params={"scope": SCOPE, "page": 2, "page_size": 1}
    ).json()

    assert body["page"] == 2
    assert body["page_size"] == 1
    assert body["pages"] == 2
    assert len(body["items"]) == 1


def test_cases_count_all_rows_before_limit(tmp_path: Path) -> None:
    """样本总数不受旧 limit=200 截断：SQL 分页先计数再取当前页。"""
    database = build_store(tmp_path / "memory.sqlite")
    store = RetrievalFeedbackStore(database)
    try:
        chunk_id = store.db.execute("SELECT id FROM chunks LIMIT 1").fetchone()[0]
        for index in range(5):
            trace_id = store.trace(SCOPE, f"query {index}", 3, [chunk_id], "{}")
            store.feedback(SCOPE, trace_id, "success", "unknown", [chunk_id])
    finally:
        store.close()
    client = make_client_for(training_labeling, database, tmp_path)

    body = client.get(
        "/api/training/cases",
        params={"scope": SCOPE, "limit": 2, "page": 1, "page_size": 2},
    ).json()

    assert body["total"] == 5
    assert body["pages"] == 3
    assert len(body["items"]) == 2
    assert body["replay_ready"] == 5


def test_cases_reject_invalid_pagination(tmp_path: Path) -> None:
    """非法分页参数返回 400。"""
    database = tmp_path / "memory.sqlite"
    seed_rsi(database)
    client = make_client_for(training_labeling, database, tmp_path)

    response = client.get("/api/training/cases", params={"scope": SCOPE, "page_size": 0})

    assert response.status_code == 400
    assert "page_size" in response.json()["detail"]


def test_cases_require_scope(tmp_path: Path) -> None:
    """空白 scope 返回 400。"""
    database = tmp_path / "memory.sqlite"
    seed_rsi(database)
    client = make_client_for(training_labeling, database, tmp_path)

    assert client.get("/api/training/cases").status_code == 400


def test_cases_degrade_without_rsi_tables(tmp_path: Path) -> None:
    """没有闭环表时返回空列表与 available=false。"""
    database = build_store(tmp_path / "memory.sqlite")
    client = make_client_for(training_labeling, database, tmp_path)

    body = client.get("/api/training/cases", params={"scope": SCOPE}).json()

    assert body["available"] is False
    assert body["items"] == []
    assert body["total"] == 0


def test_labels_record_explicit_evidence(tmp_path: Path) -> None:
    """写入标签并回显标注人。"""
    database = tmp_path / "memory.sqlite"
    info = seed_rsi(database)
    client = make_client_for(training_labeling, database, tmp_path, allow_writes=True)

    body = client.post("/api/training/labels", json=_label_body(info, info["traces"][2])).json()

    assert body["stored"] is True
    assert body["labeled_by"] == "annotator-7"
    assert body["relevant_ids"] == [info["relevant"]]


def test_labels_require_explicit_relevant_ids(tmp_path: Path) -> None:
    """缺少 relevant_ids 时拒绝写入。"""
    database = tmp_path / "memory.sqlite"
    info = seed_rsi(database)
    client = make_client_for(training_labeling, database, tmp_path, allow_writes=True)
    body = _label_body(info, info["traces"][2])
    del body["relevant_ids"]

    response = client.post("/api/training/labels", json=body)

    assert response.status_code == 400
    assert "relevant_ids" in response.json()["detail"]


def test_labels_reject_unknown_kind(tmp_path: Path) -> None:
    """未知失败类型返回 400。"""
    database = tmp_path / "memory.sqlite"
    info = seed_rsi(database)
    client = make_client_for(training_labeling, database, tmp_path, allow_writes=True)
    body = _label_body(info, info["traces"][2])
    body["kind"] = "made_up"

    response = client.post("/api/training/labels", json=body)

    assert response.status_code == 400
    assert "kind" in response.json()["detail"]


def test_labels_require_nonempty_scope(tmp_path: Path) -> None:
    """空白 scope 的标签请求返回 400，而不是回退到全库。"""
    database = tmp_path / "memory.sqlite"
    info = seed_rsi(database)
    client = make_client_for(training_labeling, database, tmp_path, allow_writes=True)
    body = _label_body(info, info["traces"][2])
    body["scope"] = "  "

    response = client.post("/api/training/labels", json=body)

    assert response.status_code == 400
    assert "scope" in response.json()["detail"]


def test_labels_are_idempotent(tmp_path: Path) -> None:
    """重复提交同一标签不产生冲突。"""
    database = tmp_path / "memory.sqlite"
    info = seed_rsi(database)
    client = make_client_for(training_labeling, database, tmp_path, allow_writes=True)
    payload = _label_body(info, info["traces"][2])
    assert client.post("/api/training/labels", json=payload).json()["stored"] is True

    assert client.post("/api/training/labels", json=payload).json()["stored"] is False


def test_labels_forbidden_without_writes(tmp_path: Path) -> None:
    """未开启写能力时返回 403。"""
    database = tmp_path / "memory.sqlite"
    info = seed_rsi(database)
    client = make_client_for(training_labeling, database, tmp_path)

    response = client.post("/api/training/labels", json=_label_body(info, info["traces"][2]))

    assert response.status_code == 403
