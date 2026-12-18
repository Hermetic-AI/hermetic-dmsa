"""保留旧回归样例，验证模块级对照与合并语义。"""

import sqlite3
from pathlib import Path
from unittest.mock import patch

import pytest

from dmsa.memory import CodingMemory, SearchPolicy, scope_key
from dmsa.memory.coding.recheck_lookup import SqliteRecheckLookup
from dmsa.memory.kernel.recheck import RecheckRow
from dmsa.memory.kernel.recheck_merge import merge_evidence, recheck_candidates
from tests.support_state_support import add, client, http_add, http_find
from tests.test_internal_recheck import ABROAD, NEW, OLD, candidate
from tests.test_recheck_02_replay import POINTER, RULE, Q
from tests.test_recheck_lookup import POLICY, QUERY, USER, add_texts, first_pass
from tests.test_recheck_wiring import chunk_of, stage


def test_merge_filters_duplicate_sources_and_digests() -> None:
    """重复证据过滤: 同 ID 与同正文只计一次, 候选顺序不变."""
    base = [candidate("a", OLD, 1)]
    rows = [
        RecheckRow(source_id="a", text=OLD, revision=1),
        RecheckRow(source_id="copy", text=f"  {OLD}  ", revision=5),
    ]
    result = merge_evidence(base, rows)
    assert result.duplicates == 2
    assert result.added_ids == ()
    assert result.ordered[0].source_id == "a"
    assert result.changed is False


def test_merge_prefers_effective_correction() -> None:
    """明确更正: 更晚版本的同范围新值排最前, 旧值移出排序并单列."""
    base = [candidate("old", OLD, 1)]
    rows = [RecheckRow(source_id="new", text=NEW, revision=2)]
    result = merge_evidence(base, rows, limit=1)
    assert result.corrections == 1
    assert result.ordered[0].source_id == "new"
    assert result.ordered[0].text == NEW
    assert result.superseded_ids == ("old",)
    assert result.delivered_ids == ("new",)
    assert result.changed is True


def test_merge_keeps_cross_range_update_appended() -> None:
    """库中只有海外更新时, 不能据此改变国内金额."""
    base = [candidate("old", OLD, 1)]
    rows = [RecheckRow(source_id="abroad", text=ABROAD, revision=3)]
    result = merge_evidence(base, rows)
    assert result.ordered[0].source_id == "old"
    assert [item.role for item in result.ordered] == ["effective", "appended"]
    assert result.corrections == 0
    assert result.conflicts == ()


def test_merge_marks_unresolved_conflict_limited() -> None:
    """版本无法排出先后时保留双方, 冲突对单列供 05/03 复核."""
    base = [candidate("a", "国内出差，住宿上限为500元。", 2)]
    rows = [RecheckRow(source_id="b", text=NEW, revision=2)]
    result = merge_evidence(base, rows)
    assert result.superseded_ids == ()
    assert result.conflicts == (("b", "a"),)
    assert [item.role for item in result.ordered] == ["effective", "conflict_limited"]


def test_three_arms_deliver_at_same_budget(tmp_path: Path) -> None:
    """三臂对照可复现: 同一条数与字符预算下, 只有触发式补查拿到更正值.

    预期答案(600)只留在测试端; 三臂分别是「不查」「固定扩大候选并按预算截断」
    「首轮 1 条 + 一次复查」, 读取量用真实 Search/适配器计数。
    """
    memory = CodingMemory(tmp_path / "m.db")
    try:
        add_texts(memory, [OLD, NEW, ABROAD])
        base = first_pass(memory)
        assert "500" in base[0].text
        wide_hits = memory.search(QUERY, USER, 3, POLICY)
        budget_chars = len(wide_hits[0].content)
        expanded = wide_hits[0].content[:budget_chars]
        assert "500" in expanded
        report = recheck_candidates(
            QUERY,
            base,
            SqliteRecheckLookup(memory.store, scope_key(USER)),
            limit=1,
        )
        delivered = report.merge.ordered[0].text[:budget_chars]
        assert "600" in delivered
        assert "500" not in delivered
        assert report.merge.corrections == 1
        assert len(report.outcome.rows) == 2
        assert len(wide_hits) == 3
        assert 1 + len(report.outcome.rows) == len(wide_hits)
    finally:
        memory.close()


@pytest.mark.parametrize("full", [False, True])
def test_combined_http(tmp_path: Path, *, full: bool) -> None:
    """01/05 和全开档均用同一入口，回看旧版本不见新条款。"""
    policy = SearchPolicy(
        recheck=1,
        scope_revision=1,
        support_state=1,
        source_span=int(full),
        evidence_sets=int(full),
        candidate_limit=1,
        dense_weight=0,
        neighbor_window=0,
    )
    m = CodingMemory(tmp_path / "m.db", policy=policy)
    try:
        with client(m) as http:
            http_add(http, "p", POINTER)
            http_add(http, "r", RULE)
            assert http_find(http, Q, top_k=1) == [RULE]
            assert http_find(http, Q, top_k=1, known_at_revision=1) == [POINTER]
    finally:
        m.close()


def test_gate_rewrite_and_failure(tmp_path: Path) -> None:
    """补回原件的失效句不进入报告或交付，闸门故障也不放行。"""
    policy = SearchPolicy(recheck=1, support_state=1)
    m = CodingMemory(tmp_path / "m.db", policy=policy)
    try:
        add(m, "p", POINTER)
        add(m, "r", "The employee policy allows business class.\n" + RULE)
        add(m, "cancel", "The employee policy was cancelled last week.")
        ranks = {chunk_of(m, "p"): 1.0}
        result = stage(m, Q, ranks, policy)
        assert result.report.outcome.rows[0].text == RULE
        assert result.report.outcome.rows[0].start > 0
        with patch(
            "dmsa.memory.kernel.support_recheck.policy_gate", side_effect=sqlite3.OperationalError
        ):
            fault = stage(m, Q, ranks, policy)
        assert fault.ranks == ranks
        assert not fault.report.merge.added_ids
        assert fault.report.outcome.reason == "gate_failed"
        assert fault.report.outcome.sql_count == 1
    finally:
        m.close()


def test_prefix_cannot_spend_only_row(tmp_path: Path) -> None:
    """R70 不应占掉 R7 的唯一一行。"""
    from dmsa.memory.kernel.recheck import RecheckTarget

    m = CodingMemory(tmp_path / "m.db")
    try:
        add(m, "r", RULE)
        add(m, "f", "修订 R70：上限为900元。")
        rows = SqliteRecheckLookup(m.store, "u")([RecheckTarget("pointer", "R7")], limit=1)
        assert [r.text for r in rows] == [RULE]
    finally:
        m.close()
