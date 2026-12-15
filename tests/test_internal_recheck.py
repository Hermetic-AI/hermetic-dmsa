"""库内证据复查规则版: 触发判断、一次性额度、去重与合并的单元测试.

覆盖: 证据充分/空结果/预算耗尽/已复查时停止; 同范围冲突按版本分流; 修订指针、
例外引用与失效标志触发补查; 端口不被多余调用; 补查异常只降级; 合并的重复过滤、
明确更正优先、跨范围更新不越界、未决冲突保留双方、失效来源不进排序。
"""

from __future__ import annotations

import pytest

from dmsa.memory.coding.models import CodingMemoryValidationError
from dmsa.memory.kernel.recheck import (
    SIGNAL_CONFLICT,
    SIGNAL_DISPUTED,
    SIGNAL_OBSOLETE,
    SIGNAL_REFERENCE,
    SIGNAL_REVISION,
    SIGNAL_UNSUPPORTED,
    STOP_ALREADY,
    STOP_BUDGET,
    STOP_HEALTHY,
    STOP_NO_EVIDENCE,
    STOP_NO_KEY,
    STOP_ORDERED,
    LookupOutcome,
    RecheckBudget,
    RecheckCandidate,
    RecheckKey,
    RecheckRow,
    RecheckTarget,
    lookup_once,
    plan_recheck,
    same_clause,
)
from dmsa.memory.kernel.recheck_merge import merge_evidence, recheck_candidates

OLD = "国内出差，住宿上限为500元，后续以修订通知为准。"
NEW = "从2025年起，国内出差住宿上限改为600元。"
ABROAD = "海外出差，住宿上限为900元。"


def candidate(
    source_id: str,
    text: str,
    revision: int = 0,
    *,
    superseded: bool = False,
    revoked: bool = False,
    unsupported: bool = False,
    disputed: bool = False,
    clause: str = "",
) -> RecheckCandidate:
    """构造一条复查候选."""
    return RecheckCandidate(
        source_id=source_id,
        text=text,
        revision=revision,
        superseded=superseded,
        revoked=revoked,
        unsupported=unsupported,
        disputed=disputed,
        clause=clause,
    )


class RecordingLookup:
    """记录调用次数并可注入结果或异常的只读端口替身."""

    def __init__(self, rows: tuple[RecheckRow, ...] = (), error: Exception | None = None) -> None:
        self.rows = rows
        self.error = error
        self.calls: list[dict[str, object]] = []

    def __call__(
        self,
        targets: object,
        *,
        limit: int,
        known_rev: int | None,
        valid_at: str | None,
    ) -> tuple[RecheckRow, ...]:
        self.calls.append({"limit": limit, "known_rev": known_rev, "valid_at": valid_at})
        if self.error is not None:
            raise self.error
        return self.rows


def test_healthy_evidence_stops_and_never_reads() -> None:
    """正常路径: 无冲突、无指针、无失效标志时直接停止且不触库."""
    candidates = [candidate("a", "国内出差，住宿上限为500元。"), candidate("b", "周末喜欢喝茶。")]
    decision = plan_recheck("国内标准", candidates)
    assert decision.action == "stop"
    assert decision.reason == STOP_HEALTHY
    assert decision.should_lookup is False
    port = RecordingLookup()
    outcome = lookup_once(port, decision)
    assert outcome.attempted is False
    assert port.calls == []


def test_empty_candidates_stop_without_lookup() -> None:
    """边界: 首轮没有任何候选时不做无依据的补查."""
    decision = plan_recheck("国内标准", [])
    assert decision.reason == STOP_NO_EVIDENCE
    assert decision.targets == ()


def test_budget_exhausted_and_already_rechecked_stop() -> None:
    """异常路径: 额度为 0 或本轮已复查时不再产出第二次计划."""
    candidates = [candidate("a", OLD)]
    exhausted = plan_recheck("国内标准", candidates, budget=RecheckBudget(max_lookups=0))
    assert exhausted.reason == STOP_BUDGET
    again = plan_recheck("国内标准", candidates, already_rechecked=True)
    assert again.reason == STOP_ALREADY


def test_conflict_ordered_by_revision_is_reported_not_reread() -> None:
    """同范围冲突已能按写入版本排出先后时, 归为排序问题并停止."""
    older = candidate("a", "国内出差，住宿上限为500元。", 1)
    newer = candidate("b", NEW, 3)
    decision = plan_recheck("国内标准", [older, newer])
    assert decision.action == "stop"
    assert decision.reason == STOP_ORDERED
    assert decision.targets == ()


def test_unresolved_conflict_triggers_one_clause_lookup() -> None:
    """同范围、同版本、取值不同属于未决冲突, 只产出一条合并后的条款目标."""
    left = candidate("a", "国内出差，住宿上限为500元。", 2)
    right = candidate("b", NEW, 2)
    decision = plan_recheck("国内标准", [left, right])
    assert decision.action == "lookup"
    assert SIGNAL_CONFLICT in decision.signals
    assert len(decision.targets) == 1
    assert decision.targets[0].kind == "clause"
    assert decision.limit == RecheckBudget().max_candidates


def test_revision_hint_triggers_clause_lookup_with_scope_terms() -> None:
    """候选自带「以修订通知为准」时沿同范围补查, 检索词不含数字与虚词."""
    decision = plan_recheck("国内标准", [candidate("a", OLD, 1)])
    assert decision.action == "lookup"
    assert SIGNAL_REVISION in decision.signals
    target = decision.targets[0]
    assert target.kind == "clause"
    assert target.terms == ("国内出差", "住宿上限")


def test_pointer_id_uses_registered_key_terms() -> None:
    """候选给出修订编号时优先用调用方注册的索引词, 而不是裸编号."""
    text = "国内出差住宿上限以 R7 修订为准。"
    decision = plan_recheck(
        "国内标准", [candidate("a", text)], keys=[RecheckKey("pointer", "R7", ("修订通知",))]
    )
    assert decision.targets[0].kind == "pointer"
    assert decision.targets[0].key == "R7"
    assert decision.targets[0].terms == ("修订通知",)


def test_exception_reference_triggers_reference_lookup() -> None:
    """单条候选缺少例外正文且出现「例外表」时, 按例外词补查一次."""
    decision = plan_recheck("住宿标准", [candidate("a", "个别地区住宿标准见例外表。")])
    assert decision.action == "lookup"
    assert SIGNAL_REFERENCE in decision.signals
    assert decision.targets[0].kind == "reference"
    assert decision.targets[0].terms == ("例外表",)


def test_superseded_candidate_triggers_lookup() -> None:
    """05 标记为已被取代的旧命中触发同范围补查."""
    stale = candidate("a", "国内出差，住宿上限为500元。", 1, superseded=True)
    decision = plan_recheck("国内标准", [stale])
    assert decision.action == "lookup"
    assert SIGNAL_OBSOLETE in decision.signals


def test_unsupported_and_disputed_states_trigger_one_target() -> None:
    """05 的待补/争议状态都触发补查, 且同一条款只合并成一个目标."""
    text = "国内出差，住宿上限为500元。"
    unsupported = plan_recheck("国内标准", [candidate("a", text, 1, unsupported=True)])
    assert unsupported.action == "lookup"
    assert SIGNAL_UNSUPPORTED in unsupported.signals
    disputed = plan_recheck("国内标准", [candidate("a", text, 1, disputed=True)])
    assert disputed.action == "lookup"
    assert SIGNAL_DISPUTED in disputed.signals
    mixed = plan_recheck(
        "国内标准", [candidate("a", text, 1, unsupported=True, disputed=True, revoked=True)]
    )
    assert len(mixed.targets) == 1
    assert set(mixed.signals) == {SIGNAL_OBSOLETE, SIGNAL_UNSUPPORTED, SIGNAL_DISPUTED}


def test_no_lookup_key_stops() -> None:
    """只有虚词的修订提示无法收窄查询, 停止并保留不确定性."""
    decision = plan_recheck("标准", [candidate("a", "后续以修订通知为准。")])
    assert decision.action == "stop"
    assert decision.reason == STOP_NO_KEY


def test_public_rules_reject_invalid_inputs() -> None:
    """异常路径: 空查询、非法额度、空候选正文都被显式拒绝."""
    with pytest.raises(CodingMemoryValidationError):
        plan_recheck("", [candidate("a", OLD)])
    with pytest.raises(CodingMemoryValidationError):
        RecheckBudget(max_lookups=2)
    with pytest.raises(CodingMemoryValidationError):
        RecheckCandidate(source_id="a", text="  ")
    with pytest.raises(CodingMemoryValidationError):
        RecheckTarget(kind="clause", key="", terms=())


def test_same_clause_does_not_merge_domestic_and_abroad() -> None:
    """同范围判定不把国内与海外当成一条款."""
    assert same_clause(OLD, NEW)
    assert not same_clause(OLD, ABROAD)


def test_lookup_once_consumes_single_allowance() -> None:
    """单次补查限制: 第一次调用可执行, 第二次用剩余额度必须被拒绝."""
    decision = plan_recheck("国内标准", [candidate("a", OLD, 1)])
    port = RecordingLookup()
    first = lookup_once(port, decision)
    assert first.attempted is True
    assert first.budget.max_lookups == 0
    second = lookup_once(port, decision, budget=first.budget)
    assert second.attempted is False
    assert second.reason == STOP_BUDGET
    assert len(port.calls) == 1


def test_lookup_once_reports_error_without_raising() -> None:
    """补查超时或端口异常只降级为无新增, 且额度照旧消耗."""
    decision = plan_recheck("国内标准", [candidate("a", OLD, 1)])
    port = RecordingLookup(error=TimeoutError("slow"))
    outcome = lookup_once(port, decision)
    assert outcome.attempted is True
    assert outcome.error == "TimeoutError"
    assert outcome.rows == ()
    assert outcome.budget.max_lookups == 0
    assert outcome.elapsed_ms >= 0.0


def test_lookup_once_dedupes_same_source_and_revision() -> None:
    """同一来源同一版本被读回多次只保留一条."""
    decision = plan_recheck("国内标准", [candidate("a", OLD, 1)])
    row = RecheckRow(source_id="x", text=NEW, revision=2)
    port = RecordingLookup(rows=(row, row, RecheckRow(source_id="x", text=NEW, revision=3)))
    outcome = lookup_once(port, decision)
    assert [(item.source_id, item.revision) for item in outcome.rows] == [("x", 2), ("x", 3)]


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


def test_merge_suppresses_revoked_extra() -> None:
    """已撤销来源不进入排序, 只记录在 suppressed_ids."""
    rows = [RecheckRow(source_id="gone", text=NEW, revision=4, revoked=True)]
    result = merge_evidence([candidate("a", OLD, 1)], rows)
    assert result.suppressed_ids == ("gone",)
    assert result.added_ids == ()
    assert result.duplicates == 0


def test_merge_rejects_negative_limit() -> None:
    """边界: 负的最终条数属于非法输入."""
    with pytest.raises(CodingMemoryValidationError):
        merge_evidence([], [], limit=-1)


def test_repeated_pointer_and_cycle_stop_after_one_read() -> None:
    """重复指针只产生一个目标; 补查读回的指针链不得触发第二次读取."""
    left = candidate("a", "旧规则金额参见 R7 修订。")
    right = candidate("b", "另一份记录也参见 R7 修订。")
    decision = plan_recheck("金额上限", [left, right])
    assert [target.key for target in decision.targets] == ["R7"]
    port = RecordingLookup(
        rows=(
            RecheckRow("x", "修订 R7：金额以 R2 为准。", 2),
            RecheckRow("y", "修订 R2：金额以上次修订为准。", 3),
        )
    )
    report = recheck_candidates("金额上限", [left, right], port)
    assert len(port.calls) == 1
    assert report.outcome.budget.max_lookups == 0
    assert set(report.merge.added_ids) == {"x", "y"}
    assert report.merge.corrections == 0


def test_report_stop_reason_distinguishes_no_gain() -> None:
    """报告区分「未触发」「无新增」「仅重复」与「确有新增」."""
    base = [candidate("a", OLD, 1)]
    idle = recheck_candidates("国内标准", [candidate("b", "周末喜欢喝茶。")], RecordingLookup())
    assert idle.stop_reason == STOP_HEALTHY
    empty = recheck_candidates("国内标准", base, RecordingLookup())
    assert empty.stop_reason == "no_new_evidence"
    repeated = recheck_candidates(
        "国内标准", base, RecordingLookup(rows=(RecheckRow("a", OLD, 1),))
    )
    assert repeated.stop_reason == "duplicate_only"
    revoked = recheck_candidates(
        "国内标准", base, RecordingLookup(rows=(RecheckRow("gone", NEW, 4, revoked=True),))
    )
    assert revoked.stop_reason == "suppressed_only"
    assert isinstance(repeated.outcome, LookupOutcome)
