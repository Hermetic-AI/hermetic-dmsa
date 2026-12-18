"""证据组的准备与形态构建: 过滤候选、解析依赖冲突、生成可交付的组.

本模块只负责把"一堆候选"变成"几种可交付的证据组形态", 不做取舍; 取舍在
:mod:`dmsa.memory.kernel.evidence_sets` 里完成。
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

from dmsa.memory.coding.budget import estimate_tokens
from dmsa.memory.kernel.evidence_filter import relevant as relevant
from dmsa.memory.kernel.evidence_models import (
    EvidenceBudget,
    EvidenceCandidate,
    EvidenceSetError,
    Exclusion,
    FacetSpec,
)
from dmsa.memory.kernel.evidence_relations import (
    MAX_GROUP_WIDTH,
    alias_map,
    compatible,
    conflict_pairs,
    duplicate_representatives,
    evaluate_group,
    requires_map,
)
from dmsa.memory.kernel.evidence_relations import valid_at as within_validity
from dmsa.memory.kernel.evidence_render import render_members
from dmsa.memory.kernel.evidence_text import bound_facets, mentions_with_marker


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
    root: str = ""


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
    if any(span not in candidate.text for span in (*candidate.guards, *candidate.required_spans)):
        return Exclusion(candidate.id, "missing_span", "原文缺少必要陈述或限制")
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
    if len({c.id for c in all_candidates}) != len(all_candidates):
        raise EvidenceSetError("duplicate candidate id")
    # 依赖必须在过滤之前解析: 被过滤掉的依赖要变成"悬空引用",
    # 这样引用它的候选会被判成缺少前提, 而不是假装自己完整。
    resolved_aliases = alias_map(all_candidates) if aliases is None else dict(aliases)
    requires_all = requires_map(all_candidates, resolved_aliases)
    for item in all_candidates:
        # 被引用条款版本不符时保留依赖，不能把引用者误判为自足。
        targets = {
            target
            for alias, target in resolved_aliases.items()
            if target != item.id and mentions_with_marker(item.text, alias)
        }
        requires_all[item.id] |= targets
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
    facets_by_id = {candidate.id: bound_facets(candidate, spec_list) for candidate in pool}
    # 近重不等于可替换。保护已登记身份、不同版本、限制和坐标。
    protected = {m for group in (registered_groups or {}).values() for m in group}
    protected.update(m for deps in requires_all.values() for m in deps)
    index = {item.id: item for item in pool}
    representatives = {
        a: b
        for a, b in duplicate_representatives(pool, duplicate_threshold).items()
        if a not in protected
        and b not in protected
        and compatible(index[a], index[b])
        and index[a].text == index[b].text
        and index[a].span == index[b].span
        and index[a].guards == index[b].guards
        and facets_by_id[a] == facets_by_id[b]
        and requires_all[a] == requires_all[b]
    }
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
    conflicts |= frozenset(
        (a.id, b.id) for a in pool for b in pool if a.id < b.id and not compatible(a, b)
    )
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


def closures(prepared: PreparedContext, width: int) -> Iterable[tuple[str, tuple[str, ...]]]:
    """按结论展开 AND/OR 闭包。缺失成员不裁掉，宽度或展开超限时整组放弃。"""
    alternatives: dict[str, list[Sequence[str]]] = {}
    for group in prepared.registered_groups.values():
        if group:
            alternatives.setdefault(group[0], []).append(group[1:])

    def grounded(members: frozenset[str]) -> bool:
        """只允许有根的支撑，不能将两个互为唯一依据的结论当成完整组。"""
        done: set[str] = set()
        while True:
            ready = {
                m
                for m in members - done
                if prepared.requires[m] <= done
                and any(set(option) - {m} <= done for option in alternatives.get(m, [()]))
            }
            if not ready:
                return done == members
            done.update(ready)

    seen: set[tuple[str, ...]] = set()
    for root in prepared.by_id:
        stack = [(frozenset({root}), frozenset[str]())]
        for _ in range(512):
            if not stack:
                break
            members, done = stack.pop()
            if len(members) > width or not members.issubset(prepared.by_id):
                continue
            if members == done:
                ordered = tuple(sorted(members))
                if ordered not in seen and grounded(members):
                    seen.add(ordered)
                    yield root, ordered
                continue
            head = min(members - done)
            required = members | prepared.requires[head]
            for option in reversed(alternatives.get(head, [()])[:128]):
                stack.append((required.union(option), done | {head}))
        if root not in alternatives and prepared.requires[root]:
            yield root, (root,)


def build_variants(
    prepared: PreparedContext,
    budget: EvidenceBudget,
    max_group_width: int = MAX_GROUP_WIDTH,
) -> tuple[EvidenceVariant, ...]:
    """先构造可行组。单条显式悬空引用仅允许在带缺口说明的降级阶段使用。"""
    variants: list[EvidenceVariant] = []
    for root, members in closures(prepared, max_group_width):
        complete, reason, missing = evaluate_group(
            members, prepared.requires, prepared.by_id, prepared.conflicts
        )
        if not complete and not (reason == "missing_dependency" and missing and len(members) == 1):
            continue
        text = render_members([prepared.by_id[m] for m in members])
        relevance = max(prepared.by_id[m].score for m in members)
        facets = frozenset[str]().union(*(prepared.facets_by_id[m] for m in members))
        variants.append(
            EvidenceVariant(
                "+".join(members),
                members,
                facets,
                complete,
                reason,
                text,
                len(text),
                estimate_tokens(text),
                relevance,
                root,
            )
        )
    return tuple(sorted(variants, key=lambda v: (-v.relevance, v.key)))


def gain(
    facets: frozenset[str],
    covered: frozenset[str],
    required: frozenset[str],
    weights: Mapping[str, float],
) -> float:
    """该组能新覆盖的必需子问题权重之和."""
    return sum(weights.get(facet, 1.0) for facet in sorted((facets & required) - covered))


def coverage(variants: Sequence[EvidenceVariant], required: frozenset[str]) -> frozenset[str]:
    """完整组覆盖到的必需子问题."""
    covered: set[str] = set()
    for variant in variants:
        if variant.complete:
            covered |= variant.facets & required
    return frozenset(covered)
