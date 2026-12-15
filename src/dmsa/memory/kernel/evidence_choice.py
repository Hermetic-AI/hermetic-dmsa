"""证据组合的取舍过程: 贪心、替换、降级交付、渲染与裁剪.

本模块只做"怎么选",不决定交付什么子问题; 公开入口在
:mod:`dmsa.memory.kernel.evidence_sets`。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from dmsa.memory.coding.budget import estimate_tokens
from dmsa.memory.kernel.evidence_groups import (
    EvidenceVariant,
    PreparedContext,
    coverage,
    gain,
    selection_cost,
    variant_cost,
)
from dmsa.memory.kernel.evidence_models import (
    DegradedMember,
    EvidenceBudget,
    EvidenceCandidate,
    FacetSpec,
)
from dmsa.memory.kernel.evidence_render import (
    SEPARATOR,
    boundary_note,
    missing_annotation,
    render_candidate,
)

# 降级交付最多追加的组数, 避免残缺依据占满正文。
MAX_PARTIAL_GROUPS = 2


@dataclass(frozen=True)
class RoundResult:
    """一轮选择与渲染的结果."""

    selected: tuple[EvidenceVariant, ...]
    text: str
    order: tuple[str, ...]
    degraded: tuple[DegradedMember, ...]
    delivered: tuple[EvidenceCandidate, ...]
    covered: frozenset[str]
    missing: frozenset[str]
    labels: tuple[str, ...]
    annotation: str


def labels_for(missing: frozenset[str], specs: Sequence[FacetSpec]) -> tuple[str, ...]:
    """给未覆盖的子问题生成标注名."""
    display = {spec.facet: spec.display for spec in specs}
    return tuple(display.get(facet, facet) for facet in sorted(missing))


def fits(text: str, budget: EvidenceBudget) -> bool:
    """判断文本是否落在预算内."""
    return len(text) <= budget.char_budget and estimate_tokens(text) <= budget.token_budget


def reserve(budget: EvidenceBudget, annotation: str) -> EvidenceBudget:
    """为覆盖边界说明预留预算, 保证降级交付不会挤掉这句说明."""
    if not annotation:
        return budget
    return EvidenceBudget(
        char_budget=max(1, budget.char_budget - len(annotation) - len(SEPARATOR)),
        token_budget=max(1, budget.token_budget - estimate_tokens(annotation)),
        max_items=budget.max_items,
    )


def greedy_select(
    variants: Sequence[EvidenceVariant],
    required: frozenset[str],
    weights: Mapping[str, float],
    budget: EvidenceBudget,
) -> list[EvidenceVariant]:
    """按新增的必需子问题覆盖贪心选择证据组."""
    selected: list[EvidenceVariant] = []
    covered: frozenset[str] = frozenset()
    used: set[str] = set()
    remaining_chars = budget.char_budget
    remaining_tokens = budget.token_budget
    while True:
        best_key: tuple[float, int, float, str] | None = None
        best: EvidenceVariant | None = None
        for variant in variants:
            if not variant.complete or (used & set(variant.members)):
                continue
            if len(used) + len(variant.members) > budget.max_items:
                continue
            value = gain(variant.facets, covered, required, weights)
            if value <= 0:
                continue
            cost_chars, cost_tokens = variant_cost(variant, not selected)
            if cost_chars > remaining_chars or cost_tokens > remaining_tokens:
                continue
            key = (-value, cost_chars, -variant.relevance, variant.key)
            if best_key is None or key < best_key:
                best_key, best = key, variant
        if best is None:
            break
        cost_chars, cost_tokens = variant_cost(best, not selected)
        selected.append(best)
        covered = covered | (best.facets & required)
        used.update(best.members)
        remaining_chars -= cost_chars
        remaining_tokens -= cost_tokens
    return selected


def swap_select(
    selected: Sequence[EvidenceVariant],
    variants: Sequence[EvidenceVariant],
    required: frozenset[str],
    budget: EvidenceBudget,
) -> list[EvidenceVariant]:
    """尝试一次替换: 用未选组换掉已选组, 看能否多覆盖子问题或少占篇幅."""
    chosen = list(selected)
    for index in range(len(chosen)):
        current_covered = coverage(chosen, required)
        current_cost = selection_cost(chosen)[0]
        for candidate in variants:
            if candidate in chosen:
                continue
            trial = list(chosen)
            trial[index] = candidate
            members = [member for variant in trial for member in variant.members]
            if len(members) != len(set(members)) or len(members) > budget.max_items:
                continue
            cost, tokens = selection_cost(trial)
            if cost > budget.char_budget or tokens > budget.token_budget:
                continue
            trial_covered = coverage(trial, required)
            if trial_covered > current_covered or (
                trial_covered == current_covered and cost < current_cost
            ):
                chosen = trial
                break
    return chosen


def partial_select(
    variants: Sequence[EvidenceVariant],
    selected: Sequence[EvidenceVariant],
    required: frozenset[str],
    budget: EvidenceBudget,
) -> list[EvidenceVariant]:
    """补交付带边界说明的部分依据, 只在没有更完整答案时兜底."""
    used = {member for variant in selected for member in variant.members}
    covered = coverage(selected, required)
    used_chars, used_tokens = selection_cost(selected)
    remaining_chars = budget.char_budget - used_chars
    remaining_tokens = budget.token_budget - used_tokens
    extra: list[EvidenceVariant] = []
    incomplete = [variant for variant in variants if not variant.complete]
    ordered = sorted(
        incomplete,
        key=lambda variant: (
            -len((variant.facets & required) - covered),
            -variant.relevance,
            variant.key,
        ),
    )
    for variant in ordered:
        if len(extra) >= MAX_PARTIAL_GROUPS:
            break
        if used & set(variant.members):
            continue
        if len(used) + len(variant.members) > budget.max_items:
            continue
        if not ((variant.facets & required) - covered):
            continue
        cost_chars, cost_tokens = variant_cost(variant, not selected and not extra)
        if cost_chars > remaining_chars or cost_tokens > remaining_tokens:
            continue
        extra.append(variant)
        used.update(variant.members)
        remaining_chars -= cost_chars
        remaining_tokens -= cost_tokens
    return extra


def assemble_selection(
    selected: Sequence[EvidenceVariant],
    by_id: Mapping[str, EvidenceCandidate],
    requires: Mapping[str, frozenset[str]],
) -> tuple[str, tuple[str, ...], tuple[DegradedMember, ...], tuple[EvidenceCandidate, ...]]:
    """渲染选中的组, 并标出缺少同批前提的成员."""
    delivered_ids = {member for variant in selected for member in variant.members}
    notes: dict[str, str] = {}
    degraded: list[DegradedMember] = []
    for variant in selected:
        for member in variant.members:
            missing = tuple(sorted(requires.get(member, frozenset()) - delivered_ids))
            if missing:
                notes[member] = boundary_note(missing)
                degraded.append(DegradedMember(member, variant.key, missing, notes[member]))
    blocks: list[str] = []
    order: list[str] = []
    delivered: list[EvidenceCandidate] = []
    for variant in selected:
        for member in sorted(variant.members, key=lambda cid: (-by_id[cid].score, cid)):
            blocks.append(render_candidate(by_id[member], notes.get(member, "")))
            order.append(member)
            delivered.append(by_id[member])
    return SEPARATOR.join(blocks), tuple(order), tuple(degraded), tuple(delivered)


def run_round(
    prepared: PreparedContext,
    variants: Sequence[EvidenceVariant],
    budget: EvidenceBudget,
    specs: Sequence[FacetSpec],
    allow_partial: bool,
    annotate_missing: bool,
) -> RoundResult:
    """跑一轮选择: 贪心、替换、降级交付、渲染并裁剪到预算内."""
    required = prepared.required_facets
    selected = greedy_select(variants, required, prepared.weights, budget)
    selected = swap_select(selected, variants, required, budget)
    covered = coverage(selected, required)
    missing = required - covered
    labels = labels_for(missing, specs)
    provisional = missing_annotation(labels) if missing and annotate_missing else ""
    if allow_partial:
        selected = selected + partial_select(
            variants, selected, required, reserve(budget, provisional)
        )
    text, order, degraded, delivered = assemble_selection(
        selected, prepared.by_id, prepared.requires
    )
    while selected and not fits(text, budget):
        selected = selected[:-1]
        text, order, degraded, delivered = assemble_selection(
            selected, prepared.by_id, prepared.requires
        )
        covered = coverage(selected, required)
        missing = required - covered
        labels = labels_for(missing, specs)
    annotation = missing_annotation(labels) if missing and annotate_missing and delivered else ""
    return RoundResult(
        selected=tuple(selected),
        text=text,
        order=order,
        degraded=degraded,
        delivered=delivered,
        covered=covered,
        missing=missing,
        labels=labels,
        annotation=annotation,
    )
