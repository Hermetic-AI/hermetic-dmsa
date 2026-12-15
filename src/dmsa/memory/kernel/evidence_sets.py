"""完整证据组合的选取算法.

在同样的 top_k、字符与 token 预算下, 优先交付能共同支撑完整结论的证据组合,
而不是把相关性最高的几条逐条塞进去。做法分三步:

1. 由明确引用与已登记支持组建立"必须成套出现"的依赖, 并滤掉不可见、失效、
   过期与版本不符的候选;
2. 以"必需子问题覆盖"为目标做贪心选择与一次替换, 必要时降级交付带边界说明的
   部分依据;
3. 把选中的组渲染成正文, 交给 :mod:`dmsa.memory.kernel.evidence_render` 逐句
   复核裁剪之后的完整性。

复杂度: 设候选数为 n, 组数为 g, 组宽度上限为 w, 建组为 O(n*w^2), 贪心与替换
为 O(g^2*w), 渲染与复核为 O(交付文本长度)。n 与 g 在入口被显式截断, 不做无界枚举。
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence

from dmsa.memory.coding.budget import estimate_tokens
from dmsa.memory.kernel.evidence_choice import (
    RoundResult,
    fits,
    reserve,
    run_round,
)
from dmsa.memory.kernel.evidence_groups import PreparedContext, build_variants, prepare_context
from dmsa.memory.kernel.evidence_models import (
    EvidenceBudget,
    EvidenceCandidate,
    EvidenceGroup,
    Exclusion,
    FacetSpec,
    SelectionPlan,
)
from dmsa.memory.kernel.evidence_relations import MAX_GROUP_WIDTH
from dmsa.memory.kernel.evidence_render import SEPARATOR
from dmsa.observability import get_logger

_logger = get_logger("dmsa.memory.kernel.evidence_sets")

# 默认交付预算: 与装包器的默认上限一致, 作为只读常量复用。
DEFAULT_BUDGET = EvidenceBudget()


def select_sets(
    candidates: Sequence[EvidenceCandidate],
    *,
    specs: Sequence[FacetSpec] = (),
    budget: EvidenceBudget = DEFAULT_BUDGET,
    registered_groups: Mapping[str, Sequence[str]] | None = None,
    aliases: Mapping[str, str] | None = None,
    conflict_inputs: Iterable[tuple[str, str]] = (),
    valid_at: int | None = None,
    prefer_revision: str | None = None,
    duplicate_threshold: float = 0.93,
    max_group_width: int = MAX_GROUP_WIDTH,
    max_candidates: int = 64,
    allow_partial: bool = True,
    annotate_missing: bool = True,
) -> SelectionPlan:
    """在给定预算下选出能共同支撑完整结论的证据组合.

    candidates 是上游核验过的候选; specs 描述查询需要回答的子问题; registered_groups
    是上游登记的必须成套出现的支持组; aliases 是别名到候选 ID 的映射。返回值给出
    有序交付、覆盖情况、被排除原因与降级说明, 不改写任何原文, 也不改动既有 score。
    """
    prepared = prepare_context(
        candidates,
        specs=specs,
        aliases=aliases,
        conflict_inputs=conflict_inputs,
        registered_groups=registered_groups,
        valid_at=valid_at,
        prefer_revision=prefer_revision,
        duplicate_threshold=duplicate_threshold,
        max_candidates=max_candidates,
    )
    variants = build_variants(prepared, budget, max_group_width)
    state = run_round(prepared, variants, budget, specs, allow_partial, annotate_missing)
    diagnostics: list[str] = []
    # 覆盖边界说明必须和证据一起放得下; 放不下就用更小的预算重选一次。
    for _ in range(2):
        if not state.annotation or not state.delivered:
            break
        if fits(state.text + SEPARATOR + state.annotation, budget):
            break
        state = run_round(
            prepared,
            variants,
            reserve(budget, state.annotation),
            specs,
            allow_partial,
            annotate_missing,
        )
    if state.annotation and state.delivered and not fits(
        state.text + SEPARATOR + state.annotation, budget
    ):
        diagnostics.append("覆盖边界说明超出预算, 已在正文省略")
        state = _without_annotation(state)
    plan = _build_plan(prepared, state, specs, diagnostics)
    _logger.debug(
        "evidence sets selected",
        extra={
            "candidates": len(prepared.pool),
            "groups": len(plan.groups),
            "covered": sorted(plan.covered_facets),
            "missing": sorted(plan.missing_facets),
            "chars": plan.total_chars,
            "tokens": plan.total_tokens,
        },
    )
    return plan


def _without_annotation(state: RoundResult) -> RoundResult:
    """去掉放不下的覆盖边界说明, 证据本身保持不变."""
    return RoundResult(
        selected=state.selected,
        text=state.text,
        order=state.order,
        degraded=state.degraded,
        delivered=state.delivered,
        covered=state.covered,
        missing=state.missing,
        labels=state.labels,
        annotation="",
    )


def _build_plan(
    prepared: PreparedContext,
    state: RoundResult,
    specs: Sequence[FacetSpec],
    diagnostics: Sequence[str],
) -> SelectionPlan:
    """把一轮选择结果整理成交付方案."""
    groups = tuple(
        EvidenceGroup(
            key=variant.key,
            members=variant.members,
            facets=variant.facets,
            complete=variant.complete,
            reason=variant.reason,
            cost_chars=variant.cost_chars,
            cost_tokens=variant.cost_tokens,
            relevance=variant.relevance,
        )
        for variant in state.selected
    )
    exclusions = list(prepared.exclusions)
    delivered_ids = set(state.order)
    for candidate in prepared.pool:
        if candidate.id not in delivered_ids:
            exclusions.append(
                Exclusion(candidate.id, "not_selected", "同等预算下未进入交付组合")
            )
    final_text = state.text + (SEPARATOR + state.annotation if state.annotation else "")
    return SelectionPlan(
        groups=groups,
        order=state.order,
        rendered=final_text,
        covered_facets=state.covered,
        missing_facets=state.missing,
        missing_labels=state.labels,
        total_chars=len(final_text),
        total_tokens=estimate_tokens(final_text),
        exclusions=tuple(exclusions),
        degraded=state.degraded,
        delivered=state.delivered,
        annotation=state.annotation,
        diagnostics=tuple(diagnostics),
        requires=tuple(
            (candidate.id, tuple(sorted(prepared.requires.get(candidate.id, frozenset()))))
            for candidate in state.delivered
        ),
        facet_labels=tuple((spec.facet, spec.display) for spec in specs),
    )
