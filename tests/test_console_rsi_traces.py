"""RSI 控制台只读接口：轨迹列表、标签过滤与分页边界。"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from dmsa.console.api import rsi_read
from tests.console_rsi_support import SCOPE, seed_rsi
from tests.console_support import build_store, make_client_for


def _legacy_feedback_table(path: Path, trace_id: str, relevant: str) -> None:
    """把 rsi_feedback 换成没有 trace_id 主键约束的旧表并写入两行标签。"""
    db = sqlite3.connect(str(path))
    try:
        with db:
            db.execute("DROP TABLE rsi_feedback")
            db.execute(
                "CREATE TABLE rsi_feedback (trace_id TEXT, outcome TEXT, kind TEXT, "
                "relevant TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP)"
            )
            db.execute(
                "INSERT INTO rsi_feedback(trace_id,outcome,kind,relevant,created_at) "
                "VALUES(?,?,?,?,?)",
                (
                    trace_id,
                    "failure",
                    "missing_context",
                    json.dumps([relevant]),
                    "2026-01-01 00:00:00",
                ),
            )
            db.execute(
                "INSERT INTO rsi_feedback(trace_id,outcome,kind,relevant,created_at) "
                "VALUES(?,?,?,?,?)",
                (trace_id, "success", "redundancy", json.dumps([]), "2026-01-02 00:00:00"),
            )
    finally:
        db.close()


def test_traces_expose_labels_and_hits(tmp_path: Path) -> None:
    """轨迹带命中列表、任务标识与标签状态。"""
    database = tmp_path / "memory.sqlite"
    info = seed_rsi(database)
    client = make_client_for(rsi_read, database, tmp_path)

    body = client.get("/api/rsi/traces", params={"scope": SCOPE}).json()

    assert body["total"] == 3
    labeled = [item for item in body["items"] if item["labeled"]]
    assert len(labeled) == 2
    assert labeled[0]["relevant_ids"] == [info["relevant"]]
    assert labeled[0]["kind"] == "missing_context"
    assert labeled[0]["hits"]


def test_traces_filter_by_label_state(tmp_path: Path) -> None:
    """``labeled=0`` 只返回未标注轨迹。"""
    database = tmp_path / "memory.sqlite"
    seed_rsi(database)
    client = make_client_for(rsi_read, database, tmp_path)

    unlabeled = client.get("/api/rsi/traces", params={"scope": SCOPE, "labeled": "0"}).json()
    labeled = client.get("/api/rsi/traces", params={"scope": SCOPE, "labeled": "1"}).json()

    assert unlabeled["total"] == 1
    assert unlabeled["items"][0]["labeled"] is False
    assert labeled["total"] == 2


def test_traces_reject_unknown_labeled_filter(tmp_path: Path) -> None:
    """未知的 labeled 取值返回 400。"""
    database = tmp_path / "memory.sqlite"
    seed_rsi(database)
    client = make_client_for(rsi_read, database, tmp_path)

    response = client.get("/api/rsi/traces", params={"scope": SCOPE, "labeled": "maybe"})

    assert response.status_code == 400
    assert "labeled" in response.json()["detail"]


def test_traces_default_to_first_page_of_forty(tmp_path: Path) -> None:
    """不带分页参数时返回统一信封：第 1 页、每页 40 条。"""
    database = tmp_path / "memory.sqlite"
    seed_rsi(database)
    client = make_client_for(rsi_read, database, tmp_path)

    body = client.get("/api/rsi/traces", params={"scope": SCOPE}).json()

    assert body["page"] == 1
    assert body["page_size"] == 40
    assert body["pages"] == 1
    assert body["total"] == 3


def test_traces_paginate_server_side(tmp_path: Path) -> None:
    """第二页只返回剩余行，total 始终是过滤后的真实行数。"""
    database = tmp_path / "memory.sqlite"
    seed_rsi(database)
    client = make_client_for(rsi_read, database, tmp_path)

    body = client.get("/api/rsi/traces", params={"scope": SCOPE, "page": 2, "page_size": 2}).json()

    assert body["page"] == 2
    assert body["page_size"] == 2
    assert body["pages"] == 2
    assert body["total"] == 3
    assert len(body["items"]) == 1


def test_traces_total_is_not_page_length(tmp_path: Path) -> None:
    """每页 1 条时 total 仍然是 3，而不是当前页长度。"""
    database = tmp_path / "memory.sqlite"
    seed_rsi(database)
    client = make_client_for(rsi_read, database, tmp_path)

    body = client.get("/api/rsi/traces", params={"scope": SCOPE, "page_size": 1}).json()

    assert body["total"] == 3
    assert len(body["items"]) == 1


def test_traces_accept_legacy_limit_as_page_size(tmp_path: Path) -> None:
    """只给 limit 时等价于 page_size=limit、page=1。"""
    database = tmp_path / "memory.sqlite"
    seed_rsi(database)
    client = make_client_for(rsi_read, database, tmp_path)

    body = client.get("/api/rsi/traces", params={"scope": SCOPE, "limit": 2}).json()

    assert body["page"] == 1
    assert body["page_size"] == 2
    assert body["total"] == 3
    assert len(body["items"]) == 2


def test_traces_page_wins_over_legacy_limit(tmp_path: Path) -> None:
    """同时给出 page 与 limit 时按 page 切片，limit 只决定每页条数。"""
    database = tmp_path / "memory.sqlite"
    seed_rsi(database)
    client = make_client_for(rsi_read, database, tmp_path)

    body = client.get("/api/rsi/traces", params={"scope": SCOPE, "page": 2, "limit": 2}).json()

    assert body["page"] == 2
    assert body["page_size"] == 2
    assert len(body["items"]) == 1


@pytest.mark.parametrize(
    ("params", "needle"),
    [
        ({"page": 0}, "page"),
        ({"page": "abc"}, "page"),
        ({"page_size": 0}, "page_size"),
        ({"page_size": 201}, "page_size"),
        ({"limit": 0}, "page_size"),
    ],
)
def test_traces_reject_invalid_pagination(
    tmp_path: Path, params: dict[str, str | int], needle: str
) -> None:
    """非法分页参数返回 400，绝不静默回退或截断。"""
    database = tmp_path / "memory.sqlite"
    seed_rsi(database)
    client = make_client_for(rsi_read, database, tmp_path)

    response = client.get("/api/rsi/traces", params={"scope": SCOPE, **params})

    assert response.status_code == 400
    assert needle in response.json()["detail"]


def test_traces_keep_labeled_filter_while_paginating(tmp_path: Path) -> None:
    """labeled 过滤与分页组合时 total 是过滤后的真实行数。"""
    database = tmp_path / "memory.sqlite"
    seed_rsi(database)
    client = make_client_for(rsi_read, database, tmp_path)

    body = client.get(
        "/api/rsi/traces", params={"scope": SCOPE, "labeled": "1", "page_size": 1}
    ).json()

    assert body["total"] == 2
    assert body["pages"] == 2
    assert len(body["items"]) == 1
    assert body["items"][0]["labeled"] is True


def test_traces_deduplicate_multiple_feedback_rows(tmp_path: Path) -> None:
    """旧库缺少主键约束时，一条轨迹只算一行并取最新标签。"""
    database = tmp_path / "memory.sqlite"
    info = seed_rsi(database)
    _legacy_feedback_table(database, info["traces"][0], info["relevant"])
    client = make_client_for(rsi_read, database, tmp_path)

    body = client.get("/api/rsi/traces", params={"scope": SCOPE}).json()

    assert body["total"] == 3
    assert len(body["items"]) == 3
    newest = next(item for item in body["items"] if item["trace_id"] == info["traces"][0])
    assert newest["outcome"] == "success"
    assert newest["kind"] == "redundancy"
    assert newest["relevant_ids"] == []
    labeled = client.get("/api/rsi/traces", params={"scope": SCOPE, "labeled": "1"}).json()
    assert labeled["total"] == 1


def test_traces_degrade_without_rsi_tables(tmp_path: Path) -> None:
    """没有闭环表时返回空分页信封与 available=false。"""
    database = build_store(tmp_path / "memory.sqlite")
    client = make_client_for(rsi_read, database, tmp_path)

    body = client.get("/api/rsi/traces", params={"scope": SCOPE, "page": 3}).json()

    assert body["available"] is False
    assert body["items"] == []
    assert body["total"] == 0
    assert body["page"] == 3
    assert body["pages"] == 1


def test_traces_reject_scope_starting_with_separator(tmp_path: Path) -> None:
    """以 ``#`` 开头的分区键无法归属到用户，直接报错。"""
    database = tmp_path / "memory.sqlite"
    seed_rsi(database)
    client = make_client_for(rsi_read, database, tmp_path)

    response = client.get("/api/rsi/traces", params={"scope": "#repo-a"})

    assert response.status_code == 400
    assert "scope" in response.json()["detail"]
