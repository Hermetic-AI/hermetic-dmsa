"""训练工作台接口：评测行导入生成可回放轨迹。"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from dmsa.console.api import rsi_read, training_labeling
from tests.console_rsi_support import SCOPE, read_events, seed_rsi
from tests.console_support import make_client_for
from tests.console_training_support import (
    BLANK_RUN,
    CODING_RUN,
    VERTICAL_RUN,
    _import,
    _label_body,
    _write_artifacts,
)


def test_import_eval_case_creates_replayable_trace(tmp_path: Path) -> None:
    """垂直产物的 question 成为查询，并在本库留下未标注的可回放轨迹。"""
    database = tmp_path / "memory.sqlite"
    seed_rsi(database)
    _write_artifacts(tmp_path)
    client = make_client_for(training_labeling, database, tmp_path, allow_writes=True)
    reader = make_client_for(rsi_read, database, tmp_path)

    body = _import(client, VERTICAL_RUN, row_index=0).json()
    traces = reader.get("/api/rsi/traces", params={"scope": SCOPE}).json()

    assert body["query"] == "cache returns stale data"
    assert body["scope"] == SCOPE
    assert body["top_k"] == 5
    assert body["needs_label"] is True
    assert body["source"] == {"run_id": VERTICAL_RUN, "row_index": 0, "case_id": "q-0"}
    assert isinstance(body["hits"], list)
    assert traces["total"] == 4
    imported = next(item for item in traces["items"] if item["trace_id"] == body["trace_id"])
    assert imported["task_id"] == f"eval:{VERTICAL_RUN}:q-0"
    assert imported["labeled"] is False


def test_import_eval_case_records_event_without_raw_query(tmp_path: Path) -> None:
    """审计事件记录溯源字段与查询摘要，绝不落查询正文。"""
    database = tmp_path / "memory.sqlite"
    seed_rsi(database)
    _write_artifacts(tmp_path)
    client = make_client_for(training_labeling, database, tmp_path, allow_writes=True)

    body = _import(client, VERTICAL_RUN, row_index=0).json()
    row = next(item for item in read_events(database) if item["kind"] == "eval_case_imported")
    payload = json.loads(row["payload"])

    assert payload["run_id"] == VERTICAL_RUN
    assert payload["row_index"] == 0
    assert payload["case_id"] == "q-0"
    assert payload["trace_id"] == body["trace_id"]
    assert payload["scope"] == SCOPE
    assert payload["query_sha256"] == hashlib.sha256(b"cache returns stale data").hexdigest()
    assert "cache returns stale data" not in json.dumps(payload)


def test_import_eval_case_derives_query_from_nested_case(tmp_path: Path) -> None:
    """coding 产物的 ``case.query`` 也能派生查询正文。"""
    database = tmp_path / "memory.sqlite"
    seed_rsi(database)
    _write_artifacts(tmp_path)
    client = make_client_for(training_labeling, database, tmp_path, allow_writes=True)

    body = _import(client, CODING_RUN, row_index=1).json()

    assert body["query"] == "retry backoff"
    assert body["source"] == {"run_id": CODING_RUN, "row_index": 1, "case_id": "bug-retry-002"}


def test_import_eval_case_accepts_case_id_locator(tmp_path: Path) -> None:
    """case_id 定位行，并回显解析出的行序。"""
    database = tmp_path / "memory.sqlite"
    seed_rsi(database)
    _write_artifacts(tmp_path)
    client = make_client_for(training_labeling, database, tmp_path, allow_writes=True)

    body = _import(client, VERTICAL_RUN, case_id="q-1").json()

    assert body["query"] == "retry loop never backs off"
    assert body["source"] == {"run_id": VERTICAL_RUN, "row_index": 1, "case_id": "q-1"}


def test_import_eval_case_accepts_explicit_query(tmp_path: Path) -> None:
    """行内没有查询正文时使用调用方显式给出的 query。"""
    database = tmp_path / "memory.sqlite"
    seed_rsi(database)
    _write_artifacts(tmp_path)
    client = make_client_for(training_labeling, database, tmp_path, allow_writes=True)

    body = _import(client, BLANK_RUN, row_index=0, query="explicit cache question").json()

    assert body["query"] == "explicit cache question"
    assert body["source"]["case_id"] == "no-query-001"


def test_import_eval_case_falls_back_to_row_index_without_case_id(tmp_path: Path) -> None:
    """行内没有任何标识字段时 task_id 退回到行序，source.case_id 为空串。"""
    database = tmp_path / "memory.sqlite"
    seed_rsi(database)
    _write_artifacts(tmp_path)
    client = make_client_for(training_labeling, database, tmp_path, allow_writes=True)
    reader = make_client_for(rsi_read, database, tmp_path)

    body = _import(client, BLANK_RUN, row_index=1, query="explicit cache question").json()
    traces = reader.get("/api/rsi/traces", params={"scope": SCOPE}).json()

    assert body["source"] == {"run_id": BLANK_RUN, "row_index": 1, "case_id": ""}
    imported = next(item for item in traces["items"] if item["trace_id"] == body["trace_id"])
    assert imported["task_id"] == f"eval:{BLANK_RUN}:1"


def test_import_eval_case_requires_query_when_row_has_none(tmp_path: Path) -> None:
    """既没有行内查询也没有显式 query 时报错，而不是拿样本标识冒充查询。"""
    database = tmp_path / "memory.sqlite"
    seed_rsi(database)
    _write_artifacts(tmp_path)
    client = make_client_for(training_labeling, database, tmp_path, allow_writes=True)

    response = _import(client, BLANK_RUN, row_index=0)

    assert response.status_code == 400
    assert "query" in response.json()["detail"]


def test_import_eval_case_rejects_unknown_run(tmp_path: Path) -> None:
    """未知 run_id 返回 400。"""
    database = tmp_path / "memory.sqlite"
    seed_rsi(database)
    _write_artifacts(tmp_path)
    client = make_client_for(training_labeling, database, tmp_path, allow_writes=True)

    response = _import(client, "missing-run", row_index=0)

    assert response.status_code == 400
    assert "unknown run id" in response.json()["detail"]


def test_import_eval_case_rejects_out_of_range_row_index(tmp_path: Path) -> None:
    """越界 row_index 返回 400。"""
    database = tmp_path / "memory.sqlite"
    seed_rsi(database)
    _write_artifacts(tmp_path)
    client = make_client_for(training_labeling, database, tmp_path, allow_writes=True)

    response = _import(client, VERTICAL_RUN, row_index=99)

    assert response.status_code == 400
    assert "row_index" in response.json()["detail"]


def test_import_eval_case_rejects_unknown_case_id(tmp_path: Path) -> None:
    """产物里没有的 case_id 返回 400。"""
    database = tmp_path / "memory.sqlite"
    seed_rsi(database)
    _write_artifacts(tmp_path)
    client = make_client_for(training_labeling, database, tmp_path, allow_writes=True)

    response = _import(client, VERTICAL_RUN, case_id="q-404")

    assert response.status_code == 400
    assert "case id" in response.json()["detail"]


def test_import_eval_case_requires_locator(tmp_path: Path) -> None:
    """既没有 row_index 也没有 case_id 时报错。"""
    database = tmp_path / "memory.sqlite"
    seed_rsi(database)
    _write_artifacts(tmp_path)
    client = make_client_for(training_labeling, database, tmp_path, allow_writes=True)

    response = _import(client, VERTICAL_RUN)

    assert response.status_code == 400
    assert "row_index or case_id" in response.json()["detail"]


@pytest.mark.parametrize("bad", [0, 101, True, "5"])
def test_import_eval_case_rejects_invalid_top_k(tmp_path: Path, bad: Any) -> None:
    """越界或非整数 top_k 返回 400。"""
    database = tmp_path / "memory.sqlite"
    seed_rsi(database)
    _write_artifacts(tmp_path)
    client = make_client_for(training_labeling, database, tmp_path, allow_writes=True)

    response = _import(client, VERTICAL_RUN, row_index=0, top_k=bad)

    assert response.status_code == 400
    assert "top_k" in response.json()["detail"]


def test_import_eval_case_honours_top_k(tmp_path: Path) -> None:
    """top_k 透传给检索，命中不超过上限。"""
    database = tmp_path / "memory.sqlite"
    seed_rsi(database)
    _write_artifacts(tmp_path)
    client = make_client_for(training_labeling, database, tmp_path, allow_writes=True)

    body = _import(client, VERTICAL_RUN, row_index=0, top_k=1).json()

    assert body["top_k"] == 1
    assert len(body["hits"]) <= 1


def test_import_eval_case_requires_scope(tmp_path: Path) -> None:
    """缺少 scope 返回 400。"""
    database = tmp_path / "memory.sqlite"
    seed_rsi(database)
    _write_artifacts(tmp_path)
    client = make_client_for(training_labeling, database, tmp_path, allow_writes=True)

    response = client.post(
        "/api/training/import-eval-case", json={"run_id": VERTICAL_RUN, "row_index": 0}
    )

    assert response.status_code == 400
    assert "scope" in response.json()["detail"]


def test_import_eval_case_forbidden_without_writes(tmp_path: Path) -> None:
    """未开启写能力时返回 403。"""
    database = tmp_path / "memory.sqlite"
    seed_rsi(database)
    _write_artifacts(tmp_path)
    client = make_client_for(training_labeling, database, tmp_path)

    response = _import(client, VERTICAL_RUN, row_index=0)

    assert response.status_code == 403


def test_import_eval_case_bridges_to_explicit_labeling(tmp_path: Path) -> None:
    """导入只产生待标注轨迹；标签仍必须由调用方显式给出。"""
    database = tmp_path / "memory.sqlite"
    info = seed_rsi(database)
    _write_artifacts(tmp_path)
    client = make_client_for(training_labeling, database, tmp_path, allow_writes=True)
    reader = make_client_for(rsi_read, database, tmp_path)

    imported = _import(client, VERTICAL_RUN, row_index=0).json()
    unlabeled = reader.get("/api/rsi/traces", params={"scope": SCOPE, "labeled": "0"}).json()
    label = client.post("/api/training/labels", json=_label_body(info, imported["trace_id"])).json()
    labeled = reader.get("/api/rsi/traces", params={"scope": SCOPE, "labeled": "1"}).json()

    assert unlabeled["total"] == 2
    assert label["stored"] is True
    assert labeled["total"] == 3
