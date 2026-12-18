"""库内复查规划、停止条件、端口异常与合并测试。"""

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


def test_unresolved_conflict_is_a_state_gap() -> None:
    """同范围同版本冲突交状态闸门，没有引用不再补读。"""
    left = candidate("a", "国内出差，住宿上限为500元。", 2)
    right = candidate("b", NEW, 2)
    decision = plan_recheck("国内标准", [left, right])
    assert decision.action == "stop"
    assert SIGNAL_CONFLICT in decision.signals
    assert not decision.targets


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


@pytest.mark.parametrize(
    ("flag", "signal"),
    [
        ("superseded", SIGNAL_OBSOLETE),
        ("unsupported", SIGNAL_UNSUPPORTED),
        ("disputed", SIGNAL_DISPUTED),
    ],
)
def test_status_without_a_lookup_key_skips_read(flag: str, signal: str) -> None:
    """无精确后继键的状态异常不产生查询。"""
    port = RecordingLookup()
    stale = candidate(
        "a",
        "国内出差，住宿上限为500元。",
        1,
        superseded=flag == "superseded",
        unsupported=flag == "unsupported",
        disputed=flag == "disputed",
    )
    report = recheck_candidates("国内标准", [stale], port)
    assert report.decision.reason == STOP_NO_KEY
    assert signal in report.decision.signals
    assert not port.calls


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
