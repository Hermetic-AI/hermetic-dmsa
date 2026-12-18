"""M4 共享链路，真实接口与内部注入分开验证。"""

from dataclasses import replace
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from dmsa.memory import CodingMemory, SearchPolicy, SourceMessage
from dmsa.memory.coding import search_flow
from dmsa.memory.coding.models import SearchHit
from dmsa.memory.coding.read_frame import ReadFrame
from dmsa.memory.kernel.source_span import bound_digest
from dmsa.memory.kernel.support_groups import ORIGIN_EXPLICIT
from dmsa.memory.kernel.support_recheck import merge_fact_hits
from tests.support_state_support import (
    CONCLUSION,
    POLICY,
    QUERY,
    TRIP,
    add,
    client,
    http_add,
    http_find,
    node_for,
)
from tests.test_recheck_02_replay import POINTER, RULE, Q
from tests.test_recheck_wiring import chunk_of

FULL = SearchPolicy(
    scope_revision=1,
    support_state=1,
    recheck=1,
    evidence_sets=1,
    source_span=1,
    chunk_size=200,
    chunk_overlap=0,
    neighbor_window=0,
)
TEXT = "背景。" * 64 + "北京四月。\n住宿上限为650元。" + "说明。" * 62 + "\n培训除外。"
ASK = "北京四月住宿上限650元"


@pytest.mark.parametrize(
    "policy",
    [FULL, replace(FULL, recheck=0), SearchPolicy(source_span=1, chunk_size=200, chunk_overlap=0)],
)
def test_three_http(tmp_path: Path, policy: SearchPolicy) -> None:
    """真正 Add/Search 返回可追溯的完整限定，重复请求与重启不改变绑定。"""
    path = tmp_path / "db"
    for _ in range(2):
        m = CodingMemory(path, policy=policy)
        try:
            with client(m) as http:
                http_add(http, "r", TEXT)
                http_add(http, "r", TEXT)
                assert http_find(http, ASK, top_k=1) == [TEXT[192:]]
                assert "chars=192:400" in m.search(ASK, "u", 1)[0].content
                rows = m.store.db.execute("SELECT * FROM source_bindings").fetchall()
                assert len(rows) == 1
                assert rows[0]["digest"] == bound_digest("u", rows[0]["message_id"], 1, TEXT)
        finally:
            m.close()


def test_upgrade_and_clear(tmp_path: Path) -> None:
    """模拟旧库缺表，再开只补结构。关闭特性可用旧路径，清除后不得恢复旧记录。"""
    path = tmp_path / "db"
    m = CodingMemory(path, policy=FULL)
    add(m, "r", TEXT)
    m.store.db.execute("DROP TABLE source_bindings")
    m.store.db.commit()
    m.close()
    m = CodingMemory(path, policy=FULL)
    try:
        assert not m.search(ASK, "u", 1)
        assert add(m, "r", TEXT) == 1
        assert not m.store.db.execute("SELECT * FROM source_bindings").fetchall()
        assert m.search(ASK, "u", 1, SearchPolicy())
        m.delete_scope("u")
        assert not m.search(ASK, "u", 1, SearchPolicy())
        rev = add(m, "r", TEXT)
        assert rev > 1
        assert m.search(ASK, "u", 1)
        m.delete_scope("u")
        assert not m.store.db.execute("SELECT * FROM source_bindings").fetchall()
    finally:
        m.close()


def test_atomic(tmp_path: Path) -> None:
    """插入第二条绑定失败，第一条和请求也须回滚。"""
    from dmsa.memory.coding.models import CodingMemoryError

    m = CodingMemory(tmp_path / "db", policy=FULL)
    db = m.store.db
    db.execute(
        "CREATE TRIGGER fail_binding BEFORE INSERT ON source_bindings "
        "WHEN EXISTS(SELECT 1 FROM source_bindings) BEGIN SELECT RAISE(ABORT,'fail'); END"
    )
    messages = [SourceMessage("user", v) for v in (TEXT, TRIP)]
    tables = (
        "source_bindings",
        "requests",
        "messages",
        "chunks",
        "scope_epochs",
        "scope_claims",
        "scope_overrides",
    )
    try:
        with pytest.raises(CodingMemoryError):
            m.add("r", "u", "s", messages)
        for table in tables:
            assert not db.execute(f"SELECT 1 FROM {table}").fetchone()
    finally:
        m.close()
    m = CodingMemory(tmp_path / "db", policy=FULL)
    try:
        db = m.store.db
        for table in tables:
            assert not db.execute(f"SELECT 1 FROM {table}").fetchone()
        assert not m.search(ASK, "u", 1)
        db.execute("DROP TRIGGER fail_binding")
        for _ in range(2):
            assert m.add("r", "u", "s", messages) == 1
            assert db.execute("SELECT COUNT(*) FROM source_bindings").fetchone()[0] == 2
            assert m.search(ASK, "u", 1)[0].content.endswith(TEXT[192:])
    finally:
        m.close()


@pytest.mark.parametrize("fault", ["evict", "clear", "inject"])
def test_last_boundary(tmp_path: Path, fault: str) -> None:
    """模拟装包后撤销末片或清除，未通过装包的额外来源不能进入最终响应。"""
    m = CodingMemory(tmp_path / "db", policy=FULL)
    add(m, "r", TEXT)
    original = merge_fact_hits

    def after(*args: Any, **kwargs: Any) -> list[SearchHit]:
        hits = original(*args, **kwargs)
        assert hits
        if fault == "evict":
            m.store.db.execute(
                "UPDATE memory_stats SET evicted=1 WHERE chunk_id IN "
                "(SELECT id FROM chunks WHERE start=395)"
            )
            m.store.db.commit()
        elif fault == "clear":
            m.delete_scope("u")
        else:
            return [SearchHit(hits[0].id, "forged", 1)]
        return hits

    try:
        with patch.object(search_flow, "merge_fact_hits", after):
            assert not m.search(ASK, "u", 1)
    finally:
        m.close()


def test_receipt_after_filter(tmp_path: Path) -> None:
    """内部登记证明，注入末端去掉一个前提。"""
    m = CodingMemory(tmp_path / "db", policy=SearchPolicy(support_state=1, evidence_sets=1))
    for i, t in enumerate([TRIP, POLICY, CONCLUSION]):
        add(m, str(i), t)
    m.register_support(
        "u",
        node_for(m, "2", CONCLUSION),
        [node_for(m, "0", TRIP), node_for(m, "1", POLICY)],
        origin=ORIGIN_EXPLICIT,
    )
    trip = chunk_of(m, "0")
    original = merge_fact_hits

    def drop(*args: Any, **kwargs: Any) -> list[SearchHit]:
        hits = original(*args, **kwargs)
        assert len(hits) == 3
        return [h for h in hits if h.id != trip]

    try:
        with patch.object(search_flow, "merge_fact_hits", drop):
            assert not any(CONCLUSION in h.content for h in m.search(QUERY, "u", 3))
    finally:
        m.close()


def test_permissions_and_dense(tmp_path: Path) -> None:
    """补查有权访问未首召的来源，稠密通道不能复活被拒来源。"""
    m = CodingMemory(tmp_path / "db", policy=replace(FULL, candidate_limit=1, dense_weight=1))
    add(m, "p", POINTER)
    add(m, "r", RULE)
    cid = chunk_of(m, "r")
    rows = m.store.rows_by_ids("u", (cid,))
    try:
        assert RULE in m.search(Q, "u", 1)[0].content
        for allowed in (frozenset(), frozenset({chunk_of(m, "p")})):
            frame = ReadFrame.begin(m.store, "u", Q, m.policy, 1, None, None)
            frame.allowed_ids = allowed
            with (
                patch.object(ReadFrame, "begin", return_value=frame),
                patch.object(m.retriever, "query_vector", return_value=(1.0,)),
                patch.object(m.retriever, "dense_scan_rows", return_value=rows),
            ):
                hits = m.search(Q, "u", 1)
                assert {h.id for h in hits} <= allowed
                assert not any(RULE in h.content for h in hits)
    finally:
        m.close()


def test_fact_eviction(tmp_path: Path) -> None:
    """HTTP 的专项事实视图也须服从来源权限。"""
    m = CodingMemory(tmp_path / "db", policy=FULL)
    try:
        with client(m) as http:
            http_add(http, "a", "Ann lives in Paris.")
            assert http_find(http, "Where does Ann live?")
            m.store.db.execute("UPDATE memory_stats SET evicted=1")
            m.store.db.commit()
            assert not http_find(http, "Where does Ann live?")
    finally:
        m.close()


@pytest.mark.parametrize("count", [0, 100, 500])
def test_deadline_normal_recall(tmp_path: Path, count: int) -> None:
    """单一中文日期可交付，添加无关来源不扩大授权工作集。"""
    mem = CodingMemory(tmp_path / "dates")
    text = "红松票据报销截止日期为四月十七日"
    query = "红松票据报销截止日期是什么时候？"
    try:
        add(mem, "red", text)
        for i in range(count):
            add(mem, str(i), f"蓝鲸档案收纳指南 {i:05d}")
        assert mem.store.db.execute("SELECT count(*) FROM chunks").fetchone()[0] == 1 + count
        for policy in (SearchPolicy(), SearchPolicy(source_span=1), SearchPolicy(recheck=1), FULL):
            selected = replace(policy, neighbor_window=0, dense_weight=0)
            frame = ReadFrame.begin(mem.store, "u", query, selected, 1, None, None)
            with patch.object(ReadFrame, "begin", return_value=frame):
                hits = mem.search(query, "u", 1, selected)
            assert len(frame.checked) <= 1
            assert [hit.content.splitlines()[-1] for hit in hits] == [text]
    finally:
        mem.close()


@pytest.mark.parametrize("first", [False, True])
def test_mixed_date_rewrite(tmp_path: Path, first: bool) -> None:
    """单片时间闸门保留有效行，不能带回过期行或在摘要失配时交付。"""
    policy = SearchPolicy(support_state=1, evidence_sets=1, recheck=1)
    mem = CodingMemory(tmp_path / "mixed", policy=policy)
    line = "修订 R7：北岸差旅额度上限改为650元。"
    try:
        expired = "My gym membership is valid from 2020-01-01 until 2024-12-31."
        text = "\n".join([line, expired] if first else [expired, line])
        add(mem, "r", text)
        for span in (0, 1):
            selected = replace(policy, source_span=span)
            hits = mem.search("北岸差旅额度", "u", 2, selected, valid_at="2026-04-01")
            assert [h.content.split("\n", 1)[1] for h in hits] == [line]
            start = text.index(line)
            assert f"chars={start}:{start + len(line)}" in hits[0].content
        mem.store.db.execute("UPDATE source_bindings SET digest='bad'")
        mem.store.db.commit()
        assert not mem.search("北岸差旅额度", "u", 2, selected, valid_at="2026-04-01")
    finally:
        mem.close()
