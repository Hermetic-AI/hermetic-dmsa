"""逐条排序基线, 用于与证据组合选择做同预算对照.

三条基线分别对应设计里的三种传统做法: 只按相似度排序、排序后去重、再加来源
多样性。三者共用同一套渲染与计费口径, 保证对照只在"怎么选"这一个变量上不同。
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from dmsa.memory.coding.budget import estimate_tokens
from dmsa.memory.kernel.evidence_models import EvidenceBudget, EvidenceCandidate
from dmsa.memory.kernel.evidence_render import SEPARATOR, render_candidate
from dmsa.memory.kernel.evidence_text import jaccard

# 默认交付预算: 与装包器的默认上限一致, 作为只读常量复用。
DEFAULT_BUDGET = EvidenceBudget()


@dataclass(frozen=True)
class BaselineResult:
    """一条基线的交付结果."""

    strategy: str
    selected: tuple[str, ...]
    chars: int
    tokens: int
    text: str = ""


def _fit(
    ordered: Sequence[EvidenceCandidate],
    budget: EvidenceBudget,
    accept: Callable[[EvidenceCandidate], bool] | None = None,
) -> tuple[tuple[str, ...], str]:
    """按顺序装包, 返回选中的 ID 与正文."""
    selected: list[str] = []
    blocks: list[str] = []
    chars = 0
    tokens = 0
    for candidate in ordered:
        if len(selected) >= budget.max_items:
            break
        if accept is not None and not accept(candidate):
            continue
        block = render_candidate(candidate)
        cost_chars = len(block) + len(SEPARATOR)
        cost_tokens = estimate_tokens(block + SEPARATOR)
        if chars + cost_chars > budget.char_budget or tokens + cost_tokens > budget.token_budget:
            continue
        selected.append(candidate.id)
        blocks.append(block)
        chars += cost_chars
        tokens += cost_tokens
    return tuple(selected), SEPARATOR.join(blocks)


def ranked_baseline(
    candidates: Sequence[EvidenceCandidate],
    budget: EvidenceBudget = DEFAULT_BUDGET,
) -> BaselineResult:
    """只按相关性排序取前若干条, 不做去重."""
    ordered = sorted(candidates, key=lambda item: (-item.score, item.id))
    selected, text = _fit(ordered, budget)
    return BaselineResult("ranked", selected, len(text), estimate_tokens(text), text)


def dedup_baseline(
    candidates: Sequence[EvidenceCandidate],
    budget: EvidenceBudget = DEFAULT_BUDGET,
    threshold: float = 0.93,
) -> BaselineResult:
    """排序后过滤近重条目, 保留每段内容的第一个版本."""
    ordered = sorted(candidates, key=lambda item: (-item.score, item.id))
    kept: list[EvidenceCandidate] = []

    def accept(candidate: EvidenceCandidate) -> bool:
        if any(jaccard(candidate.text, other.text) >= threshold for other in kept):
            return False
        kept.append(candidate)
        return True

    selected, text = _fit(ordered, budget, accept)
    return BaselineResult("dedup", selected, len(text), estimate_tokens(text), text)


def diversity_baseline(
    candidates: Sequence[EvidenceCandidate],
    budget: EvidenceBudget = DEFAULT_BUDGET,
    threshold: float = 0.93,
    max_per_source: int = 2,
) -> BaselineResult:
    """在去重基础上限制单一来源的条数, 兼顾相关性与多样性."""
    ordered = sorted(candidates, key=lambda item: (-item.score, item.id))
    kept: list[EvidenceCandidate] = []
    per_source: dict[str, int] = {}

    def accept(candidate: EvidenceCandidate) -> bool:
        if any(jaccard(candidate.text, other.text) >= threshold for other in kept):
            return False
        source = candidate.source or candidate.id
        if per_source.get(source, 0) >= max_per_source:
            return False
        per_source[source] = per_source.get(source, 0) + 1
        kept.append(candidate)
        return True

    selected, text = _fit(ordered, budget, accept)
    return BaselineResult("diversity", selected, len(text), estimate_tokens(text), text)


def covered_facets(
    selected: Sequence[str],
    facets_by_id: Mapping[str, frozenset[str]],
    required: frozenset[str],
) -> frozenset[str]:
    """逐条基线覆盖到的必需子问题."""
    covered: set[str] = set()
    for candidate_id in selected:
        covered |= facets_by_id.get(candidate_id, frozenset())
    return frozenset(covered) & required
