"""影子模式: 提案只在隔离记录里评估, 正式结果不受影响.

三条硬约束:

1. 默认关闭。关闭时不解析回包、不建任务、不产生任何出站请求。
2. 影子路径只读: 它拿到正式方案与正文, 只产出"若采纳会怎样"的对比, 不修改正式
   方案, 不写索引, 不动权限与已知版本。
3. 撤权、回包过期或版本落后时直接丢弃, 不消费旧建议。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from dmsa.memory.kernel.evidence_models import EvidenceBudget, EvidenceCandidate
from dmsa.memory.kernel.evidence_proposal import (
    VERDICT_DISCARD,
    VERDICT_REJECT,
    VERDICT_SHADOW_ONLY,
    ProposalDecision,
    SetProposal,
    parse_proposal,
    validate_proposal,
)

# 影子模式开关: 默认关闭。
SHADOW_OFF = "off"
SHADOW_ON = "shadow"

# 关闭状态下的判定结果。
VERDICT_OFF = "off"

# 可计数的影子侧指标; off 模式下这些计数必须保持为零。
_COUNTERS: dict[str, int] = {"parsed": 0, "recorded": 0, "model_calls": 0}


def counters() -> Mapping[str, int]:
    """返回影子侧的计数值; 用于验证关闭时没有命中."""
    return dict(_COUNTERS)


@dataclass(frozen=True)
class ShadowRecord:
    """一次影子评估的隔离记录."""

    case: str
    mode: str
    verdict: str
    reasons: tuple[str, ...]
    proposed_groups: tuple[tuple[str, ...], ...]
    formal_order: tuple[str, ...]
    formal_text: str
    would_add: tuple[str, ...]
    would_drop: tuple[str, ...]
    applied: bool = False
    details: Mapping[str, str] = field(default_factory=dict)


def _off_record(case: str) -> ShadowRecord:
    """关闭状态下的空记录."""
    return ShadowRecord(
        case=case,
        mode=SHADOW_OFF,
        verdict=VERDICT_OFF,
        reasons=("影子模式关闭",),
        proposed_groups=(),
        formal_order=(),
        formal_text="",
        would_add=(),
        would_drop=(),
        applied=False,
    )


def run_shadow(
    payload: object,
    *,
    candidates: Sequence[EvidenceCandidate],
    formal_order: Sequence[str],
    formal_text: str,
    submitted_revision: int | None = None,
    current_revision: int | None = None,
    known_version: str | None = None,
    mode: str = SHADOW_OFF,
    case: str = "",
    authorized: bool = True,
    expired: bool = False,
    budget: EvidenceBudget | None = None,
) -> ShadowRecord:
    """在影子模式下评估一份提案, 只产出隔离记录.

    关闭、撤权、回包过期三种情况下直接返回, 不解析回包; 其余情况解析并判定,
    再与给定正式方案对比, 算出"若采纳提名会多出什么、会少什么"。正式方案本身
    只读, 记录里的 ``applied`` 恒为 False。
    """
    if mode != SHADOW_ON:
        return _off_record(case)
    if not authorized:
        return ShadowRecord(
            case=case,
            mode=SHADOW_ON,
            verdict=VERDICT_REJECT,
            reasons=("权限已撤销, 不消费旧建议",),
            proposed_groups=(),
            formal_order=tuple(formal_order),
            formal_text=formal_text,
            would_add=(),
            would_drop=(),
            applied=False,
        )
    if expired:
        return ShadowRecord(
            case=case,
            mode=SHADOW_ON,
            verdict=VERDICT_DISCARD,
            reasons=("回包已过期, 丢弃",),
            proposed_groups=(),
            formal_order=tuple(formal_order),
            formal_text=formal_text,
            would_add=(),
            would_drop=(),
            applied=False,
        )
    index = {candidate.id: candidate for candidate in candidates}
    proposal = parse_proposal(payload, tuple(index))
    _COUNTERS["parsed"] += 1
    decision = validate_proposal(
        proposal,
        index,
        submitted_revision=submitted_revision,
        current_revision=current_revision,
        known_version=known_version,
    )
    would_add: tuple[str, ...] = ()
    would_drop: tuple[str, ...] = ()
    if decision.verdict == VERDICT_SHADOW_ONLY:
        would_add = tuple(
            member
            for group in decision.accepted_groups
            for member in group
            if member not in formal_order
        )
        would_drop = tuple(
            member
            for member in formal_order
            if any(
                member in pair
                for pair in proposal.conflicts
            )
        )
    _COUNTERS["recorded"] += 1
    return ShadowRecord(
        case=case,
        mode=SHADOW_ON,
        verdict=decision.verdict,
        reasons=decision.reasons,
        proposed_groups=proposal.groups,
        formal_order=tuple(formal_order),
        formal_text=formal_text,
        would_add=would_add,
        would_drop=would_drop,
        applied=False,
    )


def proposal_from_payload(payload: object, candidates: Sequence[EvidenceCandidate]) -> SetProposal:
    """把回包解析成提案结构, 供离线误差分析使用."""
    index = {candidate.id: candidate for candidate in candidates}
    return parse_proposal(payload, tuple(index))


def decision_of(record: ShadowRecord) -> ProposalDecision:
    """从影子记录还原判定对象, 便于上层统一处理."""
    if record.verdict == VERDICT_OFF:
        return ProposalDecision(VERDICT_OFF, record.reasons, None)
    if record.verdict == VERDICT_SHADOW_ONLY:
        return ProposalDecision(
            VERDICT_SHADOW_ONLY, record.reasons, None, record.proposed_groups
        )
    return ProposalDecision(record.verdict, record.reasons, None)
