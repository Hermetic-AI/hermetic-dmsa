"""完整组统一求解。在线小池精确搜索，大池有界贪心加替换，离线可扩大精确池。"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from itertools import combinations

from dmsa.memory.coding.budget import estimate_tokens
from dmsa.memory.coding.models import SearchHit
from dmsa.memory.kernel.evidence_groups import (
    EvidenceVariant,
    PreparedContext,
    build_variants,
    coverage,
    gain,
    prepare_context,
)
from dmsa.memory.kernel.evidence_models import (
    EvidenceBudget,
    EvidenceCandidate,
    EvidenceSetError,
    FacetSpec,
)
from dmsa.memory.kernel.evidence_relations import MAX_GROUP_WIDTH
from dmsa.memory.kernel.evidence_render import SEPARATOR, render_members
from dmsa.memory.kernel.evidence_text import coalesce

# 穷举允许的最大组数; 超过说明池子太大, 应当回到在线算法。
MAX_EXHAUSTIVE_VARIANTS = 16

# 默认交付预算: 与装包器的默认上限一致, 作为只读常量复用。
DEFAULT_BUDGET = EvidenceBudget()


@dataclass(frozen=True)
class ExhaustiveResult:
    """穷举得到的参照结果."""

    covered: frozenset[str]
    selected: tuple[str, ...]
    chars: int
    tokens: int
    variants: int


Choice = tuple[EvidenceVariant, ...]
Cost = Callable[[tuple[str, ...]], tuple[int, int, int] | None]
ONLINE_LIMIT = 12


def ordered_ids(groups: Choice, ctx: PreparedContext) -> tuple[str, ...]:
    """重叠成员按第一处保留；组内按相关度与稳定 ID 排序。"""
    return tuple(
        dict.fromkeys(
            m
            for group in groups
            for m in sorted(group.members, key=lambda cid: (-ctx.by_id[cid].score, cid))
        )
    )


def optimize(
    ctx: PreparedContext,
    variants: Sequence[EvidenceVariant],
    budget: EvidenceBudget,
    cost: Cost | None = None,
    *,
    exact_limit: int = ONLINE_LIMIT,
) -> Choice:
    """在完整组并集上计费，目标依次为必需要素权重、实际篇幅、相关度和稳定编号。"""
    required = ctx.required_facets
    options = tuple(
        sorted(
            (v for v in variants if v.complete and v.facets & required),
            key=lambda v: (
                -gain(v.facets, frozenset(), required, ctx.weights),
                v.cost_chars,
                -v.relevance,
                v.key,
            ),
        )
    )
    best: Choice = ()
    best_key: tuple[float, int, int, tuple[tuple[float, str], ...], int] = (0, 0, 0, (), 0)

    def visit(trial: Choice) -> None:
        nonlocal best, best_key
        facets = coverage(trial, required)
        value = gain(facets, frozenset(), required, ctx.weights)
        if value < -best_key[0]:
            return
        ids = ordered_ids(trial, ctx)
        if any(a in ids and b in ids for a, b in ctx.conflicts):
            return
        if cost:
            measured = cost(ids)
            if measured is None:
                return
            chars, tokens, count = measured
        else:
            items = [ctx.by_id[m] for m in ids]
            body = render_members(items)
            chars, tokens, count = len(body), estimate_tokens(body), len(coalesce(items))
        if chars > budget.char_budget or tokens > budget.token_budget or count > budget.max_items:
            return
        rank = tuple(sorted((-ctx.by_id[m].score, m) for m in ids))
        key = (-value, chars, tokens, rank, len(trial))
        if key < best_key:
            best_key, best = key, trial

    if len(options) <= exact_limit:
        # 无区间合并时，最小最优解中每个组至少贡献一项独有覆盖。
        cap = len(options)
        if not any(item.span for item in ctx.pool):
            cap = min(cap, len(required), budget.max_items)
        for width in range(1, cap + 1):
            for trial in combinations(options, width):
                visit(trial)
        return best

    # 大池每轮只扩一个组；再试一次等宽替换。替换仍走同一套约束。
    for _ in range(min(len(required), budget.max_items)):
        current = best
        covered = coverage(current, required)
        for option in options:
            if (option.facets & required) - covered:
                visit((*current, option))
        if best == current:
            break
    base = best
    for index in range(len(base)):
        for option in options:
            if option not in base:
                visit((*base[:index], option, *base[index + 1 :]))
    return best


def exhaustive_reference(
    candidates: Sequence[EvidenceCandidate],
    *,
    specs: Sequence[FacetSpec] = (),
    budget: EvidenceBudget = DEFAULT_BUDGET,
    registered_groups: Mapping[str, Sequence[str]] | None = None,
    aliases: Mapping[str, str] | None = None,
    valid_at: int | None = None,
    prefer_revision: str | None = None,
    max_group_width: int = MAX_GROUP_WIDTH,
    conflict_inputs: Sequence[tuple[str, str]] = (),
) -> ExhaustiveResult:
    """穷举预算内可选的证据组组合, 返回覆盖最多的那一个."""
    if len(candidates) > MAX_EXHAUSTIVE_VARIANTS:
        raise EvidenceSetError(
            f"too many variants for exhaustive reference: {len(candidates)} candidates"
        )
    prepared = prepare_context(
        candidates,
        specs=specs,
        conflict_inputs=conflict_inputs,
        aliases=aliases,
        registered_groups=registered_groups,
        valid_at=valid_at,
        prefer_revision=prefer_revision,
    )
    variants = [
        variant for variant in build_variants(prepared, budget, max_group_width) if variant.complete
    ]
    if len(variants) > MAX_EXHAUSTIVE_VARIANTS:
        raise EvidenceSetError(f"too many variants for exhaustive reference: {len(variants)}")
    chosen = optimize(prepared, variants, budget, exact_limit=MAX_EXHAUSTIVE_VARIANTS)
    ids = ordered_ids(chosen, prepared)
    body = render_members([prepared.by_id[m] for m in ids])
    return ExhaustiveResult(
        coverage(chosen, prepared.required_facets),
        ids,
        len(body),
        estimate_tokens(body),
        len(variants),
    )


def compare_with_reference(
    candidates: Sequence[EvidenceCandidate],
    *,
    specs: Sequence[FacetSpec] = (),
    budget: EvidenceBudget = DEFAULT_BUDGET,
    registered_groups: Mapping[str, Sequence[str]] | None = None,
    aliases: Mapping[str, str] | None = None,
    valid_at: int | None = None,
    prefer_revision: str | None = None,
    max_group_width: int = MAX_GROUP_WIDTH,
    conflict_inputs: Sequence[tuple[str, str]] = (),
) -> tuple[frozenset[str], frozenset[str]]:
    """返回在线贪心与离线穷举各自覆盖到的子问题, 便于逐条对照."""
    from dmsa.memory.kernel.evidence_sets import select_sets

    reference = exhaustive_reference(
        candidates,
        specs=specs,
        conflict_inputs=conflict_inputs,
        budget=budget,
        registered_groups=registered_groups,
        aliases=aliases,
        valid_at=valid_at,
        prefer_revision=prefer_revision,
        max_group_width=max_group_width,
    )
    plan = select_sets(
        candidates,
        specs=specs,
        conflict_inputs=conflict_inputs,
        budget=budget,
        registered_groups=registered_groups,
        aliases=aliases,
        valid_at=valid_at,
        prefer_revision=prefer_revision,
        max_group_width=max_group_width,
    )
    return plan.covered_facets, reference.covered


@dataclass(frozen=True)
class Delivery:
    """内部交接，不改变 SearchHit 或对外响应。"""

    hits: tuple[SearchHit, ...]
    selected: tuple[str, ...]
    planned: tuple[str, ...]
    visible: tuple[str, ...]
    missing: tuple[str, ...]
    chars: int
    tokens: int
    dependencies: tuple[tuple[str, tuple[str, ...]], ...] = ()

    bundles: tuple[tuple[str, ...], ...] = ()

    def revalidate(
        self,
        hits: Sequence[SearchHit],
        *,
        top_k: int | None = None,
        max_chars: int | None = None,
        max_tokens: int | None = None,
    ) -> tuple[SearchHit, ...]:
        """只在逐字留存的原组内收紧预算，不能复活删改的前提或孤立的补入行。"""
        available = set(hits)
        kept = tuple(h for h in self.hits if h in available)
        actual = {h.id for h in kept}
        heads = {g[0] for _, g in self.dependencies}
        while True:
            proved = {g[0] for _, g in self.dependencies if actual.issuperset(g)}
            broken = actual & (heads - proved)
            if not broken:
                break
            actual -= broken
        groups = self.bundles or (
            *(g for _, g in self.dependencies),
            *((h.id,) for h in kept if h.id not in heads),
        )
        valid = [g for g in groups if actual.issuperset(g)]
        limit = len(kept) if top_k is None else top_k
        chars = self.chars if max_chars is None else min(self.chars, max_chars)
        tokens = self.tokens if max_tokens is None else min(self.tokens, max_tokens)

        def fits(ids: set[str]) -> bool:
            if len(ids) > limit:
                return False
            body = SEPARATOR.join(h.content for h in kept if h.id in ids)
            return len(body) <= chars and estimate_tokens(body) <= tokens

        chosen = {m for g in valid for m in g}
        if not fits(chosen) and len(valid) <= ONLINE_LIMIT:
            # 小池按已证明结论、独立根数量和原排序择优。并集只计一次共享前提。
            roots = {g[0] for g in valid}
            best: tuple[int, int, tuple[bool, ...]] = (0, 0, ())
            chosen.clear()
            for n in range(1, min(len(valid), limit) + 1):
                for trial in combinations(valid, n):
                    ids = {m for g in trial for m in g}
                    if not fits(ids):
                        continue
                    rank = tuple(h.id in ids for h in kept)
                    key = (len(ids & heads), len(ids & roots), rank)
                    if key > best:
                        chosen, best = ids, key
        elif not fits(chosen):
            # 优先保留已选完整证明，替代组同优先级时先试更短的，仍按原顺序输出。
            order = {h.id: n for n, h in enumerate(kept)}
            size = {h.id: len(h.content) for h in kept}
            chosen.clear()
            for g in sorted(
                valid, key=lambda g: (g[0] not in heads, order[g[0]], sum(size[m] for m in g), g)
            ):
                if fits(chosen.union(g)):
                    chosen.update(g)
        return tuple(h for h in kept if h.id in chosen)
