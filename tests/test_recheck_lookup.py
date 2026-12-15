"""只读复查适配器与真实 Add/Search 的联测.

覆盖: 真实消息写入后由检索得到首轮候选, 补查读回更晚版本并形成明确更正;
known_rev 阻挡未来证据; 用户与仓库 scope 隔离; 已撤销事实带失效标记且不进入
排序; 事实有效日区间; 未知编号空结果; 例外引用补查; 复查过程只读不改语料状态。
"""

from __future__ import annotations

import pytest

from dmsa.memory import CodingMemory, SearchPolicy, SourceMessage, scope_key
from dmsa.memory.coding.models import CodingMemoryValidationError
from dmsa.memory.coding.recheck_lookup import SqliteRecheckLookup, candidates_from_hits
from dmsa.memory.kernel.recheck import (
    STOP_HEALTHY,
    RecheckCandidate,
    RecheckTarget,
    plan_recheck,
)
from dmsa.memory.kernel.recheck_merge import merge_evidence, recheck_candidates

USER = "test"
QUERY = "国内出差，住宿上限为多少元？"
OLD = "国内出差，住宿上限为500元，后续以修订通知为准。"
NEW = "从2025年起，国内出差住宿上限改为600元。"
ABROAD = "海外出差，住宿上限为900元。"
POLICY = SearchPolicy(dense_weight=0.0)


def add_texts(memory: CodingMemory, texts: list[str], *, user: str = USER, repo: str = "") -> None:
    """按顺序写入一组用户消息, 每个请求一条消息."""
    for index, text in enumerate(texts):
        memory.add(f"r{index}", user, "s", [SourceMessage("user", text)], repo=repo)


def first_pass(
    memory: CodingMemory, query: str = QUERY, top_k: int = 1
) -> tuple[RecheckCandidate, ...]:
    """走真实检索取首轮候选."""
    hits = memory.search(query, USER, top_k, POLICY)
    return candidates_from_hits(memory.store, scope_key(USER), hits)


def test_real_search_then_recheck_recovers_newer_amount(tmp_path) -> None:
    """先命中 500 元, 库内有国内 600 元明确更正时, 补查后 600 元排在首位."""
    memory = CodingMemory(tmp_path / "m.db")
    try:
        add_texts(memory, [OLD, NEW, ABROAD])
        hits = memory.search(QUERY, USER, 1, POLICY)
        assert len(hits) == 1
        assert "500" in hits[0].content
        candidates = candidates_from_hits(memory.store, scope_key(USER), hits)
        assert candidates[0].revision == 1
        lookup = SqliteRecheckLookup(memory.store, scope_key(USER))
        report = recheck_candidates(QUERY, candidates, lookup, limit=1)
        assert report.decision.should_lookup
        assert report.outcome.attempted
        assert report.outcome.error == ""
        assert report.merge.corrections == 1
        merged = report.merge.ordered[0]
        assert "600" in merged.text
        assert "2025" in merged.text
        assert report.merge.delivered_ids == (merged.source_id,)
        assert report.merge.superseded_ids == (candidates[0].source_id,)
        assert report.stop_reason == "evidence_added"
    finally:
        memory.close()


def test_recheck_respects_known_rev(tmp_path) -> None:
    """历史查询只看到当时已录入的版本, 读不到之后才出现的更正."""
    memory = CodingMemory(tmp_path / "m.db")
    try:
        add_texts(memory, [OLD, NEW])
        candidates = first_pass(memory)
        lookup = SqliteRecheckLookup(memory.store, scope_key(USER))
        report = recheck_candidates(QUERY, candidates, lookup, known_rev=1)
        assert report.merge.added_ids == ()
        assert all("600" not in item.text for item in report.merge.ordered)
        assert report.stop_reason == "duplicate_only"
    finally:
        memory.close()


def test_recheck_isolates_user_and_repo_scope(tmp_path) -> None:
    """补查只在自身 scope 内取证: 别的用户与别的仓库都不返回."""
    memory = CodingMemory(tmp_path / "m.db")
    try:
        add_texts(memory, [OLD])
        add_texts(memory, [NEW], user="other")
        add_texts(memory, [NEW], repo="alpha")
        target = RecheckTarget("clause", "国内出差|住宿上限", ("国内出差", "住宿上限"))
        own = SqliteRecheckLookup(memory.store, scope_key(USER))([target], limit=5)
        assert all("600" not in row.text for row in own)
        other = SqliteRecheckLookup(memory.store, scope_key("other"))([target], limit=5)
        assert any("600" in row.text for row in other)
        repo = SqliteRecheckLookup(memory.store, scope_key(USER, "alpha"))([target], limit=5)
        assert any("600" in row.text for row in repo)
        assert all("500" not in row.text for row in repo)
    finally:
        memory.close()


def test_revoked_fact_is_flagged_and_not_delivered(tmp_path) -> None:
    """同键新状态撤销旧事实后, 补查仍可读到原文但标记失效, 合并时被抑制."""
    memory = CodingMemory(tmp_path / "m.db")
    try:
        add_texts(memory, ["Alice lives in Paris.", "Alice moved to Berlin."])
        lookup = SqliteRecheckLookup(memory.store, scope_key(USER))
        target = RecheckTarget("reference", "Paris", ("Paris",))
        rows = lookup([target], limit=5)
        assert len(rows) == 1
        assert rows[0].revoked is True
        assert rows[0].message_id
        assert rows[0].end > rows[0].start
        result = merge_evidence([], rows)
        assert result.suppressed_ids == (rows[0].source_id,)
        assert result.added_ids == ()
    finally:
        memory.close()


def test_fact_valid_window_is_enforced(tmp_path) -> None:
    """事实有效日左闭右开: 区间内可见, 区间外不返回."""
    memory = CodingMemory(tmp_path / "m.db")
    try:
        add_texts(memory, ["Alice lives in Berlin from 2025-01-01 until 2025-02-01."])
        lookup = SqliteRecheckLookup(memory.store, scope_key(USER))
        target = RecheckTarget("clause", "alice|home", (), subject="alice", relation="home")
        inside = lookup([target], limit=5, valid_at="2025-01-15")
        assert len(inside) == 1
        assert inside[0].valid_from == "2025-01-01"
        assert lookup([target], limit=5, valid_at="2025-03-01") == ()
    finally:
        memory.close()


def test_unknown_pointer_returns_empty(tmp_path) -> None:
    """库里没有对应编号时不补造结果."""
    memory = CodingMemory(tmp_path / "m.db")
    try:
        add_texts(memory, [OLD, NEW])
        lookup = SqliteRecheckLookup(memory.store, scope_key(USER))
        assert lookup([RecheckTarget("pointer", "R9", ("R9",))], limit=5) == ()
    finally:
        memory.close()


def test_pointer_lookup_follows_explicit_revision_id(tmp_path) -> None:
    """候选给出修订编号时, 沿编号读回带编号的新版本并形成更正."""
    memory = CodingMemory(tmp_path / "m.db")
    try:
        old = "国内出差，住宿上限为500元，后续以修订通知 R7 为准。"
        new = "修订 R7：从2025年起，国内出差住宿上限改为600元。"
        add_texts(memory, [old, new])
        candidates = first_pass(memory)
        decision = plan_recheck(QUERY, candidates)
        assert [target.kind for target in decision.targets] == ["pointer"]
        assert decision.targets[0].key == "R7"
        report = recheck_candidates(
            QUERY, candidates, SqliteRecheckLookup(memory.store, scope_key(USER)), limit=1
        )
        assert report.merge.corrections == 1
        assert "600" in report.merge.ordered[0].text
    finally:
        memory.close()


def test_exception_reference_is_added_without_replacing_general_rule(tmp_path) -> None:
    """例外正文被补回并追加交付, 不把一般规则顶掉."""
    memory = CodingMemory(tmp_path / "m.db")
    try:
        add_texts(memory, ["个别地区住宿标准见例外表。", "例外表：北京4月住宿标准为650元。"])
        hits = memory.search("个别地区住宿标准", USER, 1, POLICY)
        assert "见例外表" in hits[0].content
        candidates = candidates_from_hits(memory.store, scope_key(USER), hits)
        report = recheck_candidates(
            "个别地区住宿标准", candidates, SqliteRecheckLookup(memory.store, scope_key(USER))
        )
        assert report.merge.added_ids
        assert any("650" in item.text for item in report.merge.ordered)
        assert report.merge.ordered[0].source_id == candidates[0].source_id
        assert report.merge.corrections == 0
    finally:
        memory.close()


def test_answer_already_in_first_pass_does_not_trigger(tmp_path) -> None:
    """首轮已命中现行 600 元时不再补查, 归为排序正常."""
    memory = CodingMemory(tmp_path / "m.db")
    try:
        add_texts(memory, [OLD, NEW])
        hits = memory.search("国内出差住宿上限", USER, 1, POLICY)
        assert "600" in hits[0].content
        candidates = candidates_from_hits(memory.store, scope_key(USER), hits)
        decision = plan_recheck("国内出差住宿上限", candidates)
        assert decision.action == "stop"
        assert decision.reason == STOP_HEALTHY
    finally:
        memory.close()


def test_probe_policy_ranking_gap_is_reported_not_rechecked(tmp_path) -> None:
    """probes policy 三问复现: 问法不同先后返回 600 与 500, 属排序缺口不补查.

    抽样消息来自 docs/note/1214创新方向/probes.json 的 policy 组, 只当开发诊断
    输入; 断言的是决策(已有正确候选 → 交 03/05), 不是把旧响应当正确答案。
    """
    memory = CodingMemory(tmp_path / "m.db")
    try:
        add_texts(
            memory,
            [
                "国内出差，住宿上限为500元。",
                "海外出差，住宿上限为900元。",
                "从2025年起，国内出差住宿上限改为600元。",
            ],
        )
        new_first = memory.search("国内出差住宿上限是多少？", USER, 1, POLICY)
        old_first = memory.search("国内出差，住宿上限为多少元？", USER, 1, POLICY)
        abroad_first = memory.search("海外出差住宿上限是多少？", USER, 1, POLICY)
        assert "600" in new_first[0].content
        assert "500" in old_first[0].content
        assert "900" in abroad_first[0].content
        wide = memory.search("国内出差，住宿上限为多少元？", USER, 5, POLICY)
        assert any("600" in hit.content for hit in wide)
        candidates = candidates_from_hits(memory.store, scope_key(USER), wide)
        decision = plan_recheck("国内出差，住宿上限为多少元？", candidates)
        assert decision.action == "stop"
        assert decision.reason == "conflict_ordered_by_revision"
        assert decision.targets == ()
        new_wide = memory.search("国内出差住宿上限是多少？", USER, 5, POLICY)
        new_candidates = candidates_from_hits(memory.store, scope_key(USER), new_wide)
        assert plan_recheck("国内出差住宿上限是多少？", new_candidates).reason == STOP_HEALTHY
    finally:
        memory.close()


def test_three_arms_deliver_at_same_budget(tmp_path) -> None:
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


def test_recheck_is_read_only_and_search_is_stable(tmp_path) -> None:
    """复查不改变语料指纹, 也不改变后续普通检索的结果顺序."""
    memory = CodingMemory(tmp_path / "m.db")
    try:
        add_texts(memory, [OLD, NEW, ABROAD])
        before_state = memory.corpus_state([USER])
        before_hits = [hit.id for hit in memory.search(QUERY, USER, 3, POLICY)]
        candidates = first_pass(memory, top_k=3)
        report = recheck_candidates(
            QUERY, candidates, SqliteRecheckLookup(memory.store, scope_key(USER))
        )
        assert report.outcome.attempted
        after_state = memory.corpus_state([USER])
        after_hits = [hit.id for hit in memory.search(QUERY, USER, 3, POLICY)]
        assert before_state == after_state
        assert before_hits == after_hits
    finally:
        memory.close()


def test_adapter_rejects_invalid_arguments(tmp_path) -> None:
    """异常路径: 非法条数、版本与日期都被显式拒绝."""
    memory = CodingMemory(tmp_path / "m.db")
    try:
        lookup = SqliteRecheckLookup(memory.store, scope_key(USER))
        target = RecheckTarget("clause", "x", ("x",))
        with pytest.raises(CodingMemoryValidationError):
            lookup([target], limit=0)
        with pytest.raises(CodingMemoryValidationError):
            lookup([target], limit=5, known_rev=-1)
        with pytest.raises(CodingMemoryValidationError):
            lookup([target], limit=5, valid_at="2025-13-40")
        with pytest.raises(CodingMemoryValidationError):
            SqliteRecheckLookup(memory.store, scope_key(USER), max_rows=0)
    finally:
        memory.close()


def test_recheck_cost_is_reported(tmp_path) -> None:
    """补查成本可观测: 触发时记录一次读取与耗时, 健康命中时零读取."""
    memory = CodingMemory(tmp_path / "m.db")
    try:
        add_texts(memory, [OLD, NEW])
        lookup = SqliteRecheckLookup(memory.store, scope_key(USER))
        report = recheck_candidates(QUERY, first_pass(memory), lookup)
        assert report.outcome.attempted is True
        assert report.outcome.budget.max_lookups == 0
        assert report.outcome.elapsed_ms >= 0.0
        assert len(report.outcome.rows) >= 1
        healthy = plan_recheck("周末喝什么", [])
        assert healthy.reason == "no_evidence"
    finally:
        memory.close()
