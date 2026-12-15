"""小候选池下的离线穷举参照.

穷举只在离线验证里用: 它给出"在同样预算下, 完整组覆盖最多能到多少"的上界,
用来检查在线贪心没有明显跑偏。候选池过大时直接拒绝, 不做无界枚举。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from itertools import combinations

from dmsa.memory.kernel.evidence_groups import (
    build_variants,
    coverage,
    prepare_context,
)
from dmsa.memory.kernel.evidence_models import (
    EvidenceBudget,
    EvidenceCandidate,
    EvidenceSetError,
    FacetSpec,
)
from dmsa.memory.kernel.evidence_relations import MAX_GROUP_WIDTH
from dmsa.memory.kernel.evidence_sets import select_sets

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
) -> ExhaustiveResult:
    """穷举预算内可选的证据组组合, 返回覆盖最多的那一个."""
    prepared = prepare_context(
        candidates,
        specs=specs,
        aliases=aliases,
        registered_groups=registered_groups,
        valid_at=valid_at,
        prefer_revision=prefer_revision,
    )
    variants = [
        variant
        for variant in build_variants(prepared, budget, max_group_width)
        if variant.complete
    ]
    if len(variants) > MAX_EXHAUSTIVE_VARIANTS:
        raise EvidenceSetError(
            f"too many variants for exhaustive reference: {len(variants)}"
        )
    required = prepared.required_facets
    best: ExhaustiveResult | None = None
    for size in range(len(variants) + 1):
        for combination in combinations(variants, size):
            members = [member for variant in combination for member in variant.members]
            if len(members) != len(set(members)):
                continue
            chars = sum(variant.cost_chars for variant in combination)
            tokens = sum(variant.cost_tokens for variant in combination)
            if chars > budget.char_budget or tokens > budget.token_budget:
                continue
            covered = coverage(combination, required)
            if best is None:
                best = ExhaustiveResult(covered, tuple(members), chars, tokens, len(variants))
                continue
            if len(covered) > len(best.covered) or (
                len(covered) == len(best.covered) and chars < best.chars
            ):
                best = ExhaustiveResult(covered, tuple(members), chars, tokens, len(variants))
    if best is None:
        return ExhaustiveResult(frozenset(), (), 0, 0, len(variants))
    return best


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
) -> tuple[frozenset[str], frozenset[str]]:
    """返回在线贪心与离线穷举各自覆盖到的子问题, 便于逐条对照."""
    reference = exhaustive_reference(
        candidates,
        specs=specs,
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
        budget=budget,
        registered_groups=registered_groups,
        aliases=aliases,
        valid_at=valid_at,
        prefer_revision=prefer_revision,
        max_group_width=max_group_width,
    )
    return plan.covered_facets, reference.covered
