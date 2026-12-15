"""证据组的准备与形态构建: 过滤候选、解析依赖冲突、生成可交付的组.

本模块只负责把"一堆候选"变成"几种可交付的证据组形态", 不做取舍; 取舍在
:mod:`dmsa.memory.kernel.evidence_sets` 里完成。
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

from dmsa.memory.coding.budget import estimate_tokens
from dmsa.memory.kernel.evidence_models import (
    EvidenceBudget,
    EvidenceCandidate,
    Exclusion,
    FacetSpec,
)
from dmsa.memory.kernel.evidence_relations import (
    MAX_GROUP_WIDTH,
    alias_map,
    build_group_seeds,
    conflict_pairs,
    duplicate_representatives,
    evaluate_group,
    requires_map,
)
from dmsa.memory.kernel.evidence_relations import valid_at as within_validity
from dmsa.memory.kernel.evidence_render import SEPARATOR, render_candidate
from dmsa.memory.kernel.evidence_text import facet_hits


@dataclass(frozen=True)
class EvidenceVariant:
    """一种可交付的证据组形态: 成员、完整性、渲染文本与计费."""

    key: str
    members: tuple[str, ...]
    facets: frozenset[str]
    complete: bool
    reason: str
    text: str
    cost_chars: int
    cost_tokens: int
    relevance: float


@dataclass(frozen=True)
class PreparedContext:
    """选取前的准备结果: 候选池、依赖、冲突、子问题与排除记录."""

    pool: tuple[EvidenceCandidate, ...]
    by_id: dict[str, EvidenceCandidate]
    requires: dict[str, frozenset[str]]
    conflicts: frozenset[tuple[str, str]]
    facets_by_id: dict[str, frozenset[str]]
    required_facets: frozenset[str]
    weights: dict[str, float]
    registered_groups: Mapping[str, Sequence[str]]
    exclusions: tuple[Exclusion, ...]


def _rejection(
    candidate: EvidenceCandidate,
    valid_at: int | None,
    prefer_revision: str | None,
) -> Exclusion | None:
    """判断候选是否因为不可见、失效、过期或版本不符而不能参与选择."""
    if not candidate.visible:
        return Exclusion(candidate.id, "invisible", "候选对当前请求不可见")
    if not candidate.active:
        return Exclusion(candidate.id, "inactive", "上游状态核验判定该证据已失效")
    if valid_at is not None and not within_validity(candidate, valid_at):
        return Exclusion(candidate.id, "not_valid_at", "不在给定时点的有效期内")
    if prefer_revision and candidate.revision and candidate.revision != prefer_revision:
        return Exclusion(candidate.id, "revision_mismatch", "版本与已知版本上限不一致")
    return None


def prepare_context(
    candidates: Sequence[EvidenceCandidate],
    *,
    specs: Sequence[FacetSpec] = (),
    aliases: Mapping[str, str] | None = None,
    conflict_inputs: Iterable[tuple[str, str]] = (),
    registered_groups: Mapping[str, Sequence[str]] | None = None,
    valid_at: int | None = None,
    prefer_revision: str | None = None,
    duplicate_threshold: float = 0.93,
    max_candidates: int = 64,
) -> PreparedContext:
    """过滤候选、解析依赖与冲突, 并算出每个候选覆盖的子问题."""
    exclusions: list[Exclusion] = []
    all_candidates = list(candidates)
    # 依赖必须在过滤之前解析: 被过滤掉的依赖要变成"悬空引用",
    # 这样引用它的候选会被判成缺少前提, 而不是假装自己完整。
    resolved_aliases = alias_map(all_candidates) if aliases is None else dict(aliases)
    requires_all = requires_map(all_candidates, resolved_aliases)
    pool: list[EvidenceCandidate] = []
    for candidate in sorted(all_candidates, key=lambda item: (-item.score, item.id)):
        rejection = _rejection(candidate, valid_at, prefer_revision)
        if rejection is not None:
            exclusions.append(rejection)
            continue
        pool.append(candidate)
    if len(pool) > max_candidates:
        for candidate in pool[max_candidates:]:
            exclusions.append(
                Exclusion(candidate.id, "candidate_cap", f"候选池超过上限 {max_candidates}")
            )
        pool = pool[:max_candidates]
    spec_list = tuple(specs)
    facets_by_id = {
        candidate.id: frozenset(candidate.facets) | facet_hits(candidate.text, spec_list)
        for candidate in pool
    }
    representatives = duplicate_representatives(pool, duplicate_threshold)
    for candidate_id, representative in sorted(representatives.items()):
        exclusions.append(
            Exclusion(candidate_id, "duplicate", f"同源复述, 由 {representative} 代表")
        )
    pool = [candidate for candidate in pool if candidate.id not in representatives]
    requires = {
        candidate.id: frozenset(
            representatives.get(target, target)
            for target in requires_all.get(candidate.id, frozenset())
        )
        for candidate in pool
    }
    conflicts = conflict_pairs(pool, facets_by_id, conflict_inputs)
    if spec_list:
        required = frozenset(spec.facet for spec in spec_list if spec.required)
    else:
        required = frozenset().union(*facets_by_id.values()) if facets_by_id else frozenset()
    weights = {spec.facet: spec.weight for spec in spec_list}
    return PreparedContext(
        pool=tuple(pool),
        by_id={candidate.id: candidate for candidate in pool},
        requires=requires,
        conflicts=conflicts,
        facets_by_id=facets_by_id,
        required_facets=required,
        weights=weights,
        registered_groups=dict(registered_groups or {}),
        exclusions=tuple(exclusions),
    )


def build_variants(
    prepared: PreparedContext,
    budget: EvidenceBudget,
    max_group_width: int = MAX_GROUP_WIDTH,
) -> tuple[EvidenceVariant, ...]:
    """把候选池变成可交付的组形态: 完整组优先, 缺前提的组只能带边界说明."""
    seeds = build_group_seeds(
        prepared.pool,
        prepared.requires,
        prepared.conflicts,
        prepared.registered_groups,
        max_group_width,
    )
    ordered_seeds = sorted(
        seeds,
        key=lambda seed: (
            -max(
                (
                    prepared.by_id[member].score
                    for member in seed.members
                    if member in prepared.by_id
                ),
                default=0.0,
            ),
            seed.key,
        ),
    )
    variants: list[EvidenceVariant] = []
    for seed in ordered_seeds:
        members = seed.members
        if any(member not in prepared.by_id for member in members):
            continue
        complete, reason, missing = evaluate_group(
            members, prepared.requires, prepared.by_id, prepared.conflicts
        )
        text = SEPARATOR.join(render_candidate(prepared.by_id[member]) for member in members)
        cost_chars = len(text)
        cost_tokens = estimate_tokens(text)
        relevance = max(prepared.by_id[member].score for member in members)
        facets = frozenset().union(
            *(prepared.facets_by_id.get(member, frozenset()) for member in members)
        )
        if cost_chars > budget.char_budget or cost_tokens > budget.token_budget:
            continue
        if complete:
            variants.append(
                EvidenceVariant(
                    key=seed.key,
                    members=members,
                    facets=facets,
                    complete=True,
                    reason=reason,
                    text=text,
                    cost_chars=cost_chars,
                    cost_tokens=cost_tokens,
                    relevance=relevance,
                )
            )
            continue
        # 只有"缺少同批前提"可以降级交付; 版本冲突与互斥成员一律不进正文。
        if reason != "missing_dependency" or not missing:
            continue
        variants.append(
            EvidenceVariant(
                key=seed.key,
                members=members,
                facets=facets,
                complete=False,
                reason=reason,
                text=text,
                cost_chars=cost_chars,
                cost_tokens=cost_tokens,
                relevance=relevance,
            )
        )
    return tuple(variants)


def gain(
    facets: frozenset[str],
    covered: frozenset[str],
    required: frozenset[str],
    weights: Mapping[str, float],
) -> float:
    """该组能新覆盖的必需子问题权重之和."""
    return sum(weights.get(facet, 1.0) for facet in (facets & required) - covered)


def variant_cost(variant: EvidenceVariant, first: bool) -> tuple[int, int]:
    """该组在当前选择里的增量开销: 首个组不带组间分隔符."""
    if first:
        return variant.cost_chars, variant.cost_tokens
    return (
        variant.cost_chars + len(SEPARATOR),
        variant.cost_tokens + estimate_tokens(SEPARATOR),
    )


def selection_cost(variants: Sequence[EvidenceVariant]) -> tuple[int, int]:
    """整组选择的实际长度与 token: 组间只算一次分隔符."""
    if not variants:
        return (0, 0)
    chars = sum(variant.cost_chars for variant in variants) + len(SEPARATOR) * (len(variants) - 1)
    tokens = sum(variant.cost_tokens for variant in variants) + estimate_tokens(SEPARATOR) * (
        len(variants) - 1
    )
    return (chars, tokens)


def coverage(variants: Sequence[EvidenceVariant], required: frozenset[str]) -> frozenset[str]:
    """完整组覆盖到的必需子问题."""
    covered: set[str] = set()
    for variant in variants:
        if variant.complete:
            covered |= variant.facets & required
    return frozenset(covered)
