"""证据组合的取舍过程: 贪心、替换、降级交付、渲染与裁剪.

本模块只做"怎么选",不决定交付什么子问题; 公开入口在
:mod:`dmsa.memory.kernel.evidence_sets`。
"""

from __future__ import annotations

import sqlite3
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from dmsa.memory.coding.budget import estimate_tokens
from dmsa.memory.kernel.evidence_exact import optimize
from dmsa.memory.kernel.evidence_groups import (
    EvidenceVariant,
    PreparedContext,
    coverage,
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
    render_members,
)
from dmsa.memory.kernel.evidence_text import guard_sentences, split_sentences

if TYPE_CHECKING:
    from dmsa.memory.kernel.span_types import SpanChoices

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


def partial_select(
    variants: Sequence[EvidenceVariant],
    selected: Sequence[EvidenceVariant],
    required: frozenset[str],
    budget: EvidenceBudget,
    ctx: PreparedContext,
) -> list[EvidenceVariant]:
    """补交付带边界说明的部分依据, 只在没有更完整答案时兜底."""
    used = {member for variant in selected for member in variant.members}
    covered = coverage(selected, required)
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
        members = used.union(variant.members)
        if any(a in members and b in members for a, b in ctx.conflicts):
            continue
        trial = (*selected, *extra, variant)
        body = assemble_selection(trial, ctx.by_id, ctx.requires)[0]
        if not fits(body, budget):
            continue
        extra.append(variant)
        used.update(variant.members)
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
    order: list[str] = []
    delivered: list[EvidenceCandidate] = []
    for variant in selected:
        for member in sorted(variant.members, key=lambda cid: (-by_id[cid].score, cid)):
            if member in order:
                continue
            order.append(member)
            delivered.append(by_id[member])
    return render_members(delivered, notes), tuple(order), tuple(degraded), tuple(delivered)


def run_round(
    prepared: PreparedContext,
    variants: Sequence[EvidenceVariant],
    budget: EvidenceBudget,
    specs: Sequence[FacetSpec],
    allow_partial: bool,
    annotate_missing: bool,
) -> RoundResult:
    """先选可行组，再尝试带边界的部分依据，最后按实际正文复算。"""
    required = prepared.required_facets
    selected = list(optimize(prepared, variants, budget))
    covered = coverage(selected, required)
    missing = required - covered
    labels = labels_for(missing, specs)
    provisional = missing_annotation(labels) if missing and annotate_missing else ""
    if allow_partial:
        selected += partial_select(
            variants, selected, required, reserve(budget, provisional), prepared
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


def legal_rows(
    row: Mapping[str, object],
    choices: SpanChoices | None,
    required: set[str],
) -> list[Mapping[str, object]]:
    """消费 04 已核验档位，不接受脱离授权行的区间或缺少目标与限定的短档。"""
    if choices is None:
        return [row]
    if not choices.long or not choices.long.location.complete or choices.long.location.missing:
        return []
    reference = choices.long.location
    base, original = reference.start, reference.excerpt
    start = int(str(row["start"]))
    text = str(row["text"])
    end = start + len(text)
    if (
        reference.source_id != row["message_id"]
        or reference.end != base + len(original)
        or base < 0
        or start < base
        or end > reference.end
        or row.get("end", end) != end
        or original[start - base : end - base] != text
        or row.get("revision", reference.revision) != reference.revision
    ):
        return []
    if (start, end) != (base, reference.end) and (
        not reference.target or not start <= reference.target[0] < end
    ):
        return []
    # 04 的必保坐标覆盖目标所属小节。额外核对同节的否定与相邻义务句。
    guards = guard_sentences(original)
    if reference.target:
        start, end = reference.target
        if reference.heading:
            from dmsa.memory.kernel.span_segments import segment_text

            segments = segment_text(original)
            section = next((s.section for s in segments if s.start == start - base), None)
            if section is not None:
                guards = tuple(
                    g for s in segments if s.section == section for g in guard_sentences(s.text)
                )
        before = split_sentences(original[: start - base])
        after = split_sentences(original[end - base :])
        guards += tuple(line for line in (*before[-1:], *after[:1]) if "must" in line.casefold())
    legal: list[Mapping[str, object]] = []
    for option in (choices.short, choices.long):
        if not option:
            continue
        part = option.location
        if (
            part.source_id != row["message_id"]
            or part.revision != reference.revision
            or not part.complete
            or part.missing
            or not part.excerpt
            or not base <= part.start < part.end <= base + len(original)
            or original[part.start - base : part.end - base] != part.excerpt
        ):
            continue
        intervals = (*reference.required, *part.required)
        if reference.target:
            intervals += (reference.target,)
        if part.target:
            intervals += (part.target,)
        if not all(part.start <= start < end <= part.end for start, end in intervals):
            continue
        if any(g not in part.excerpt for g in (*guards, *reference.qualifiers, *part.qualifiers)):
            continue
        if any(line not in {s.strip() for s in part.excerpt.splitlines()} for line in required):
            continue
        legal.append(
            dict(
                row,
                text=part.excerpt,
                start=part.start,
                end=part.end,
                verified_context=" ".join(
                    original[a - base : b - base] for a, b in reference.required
                ),
            )
        )
    return legal


def length_choices(
    db: sqlite3.Connection,
    scope: str,
    rows: Mapping[str, Mapping[str, object]],
    query: str,
    known: int | None,
) -> dict[str, SpanChoices]:
    """从 04 已校验的整条消息生成两档。改写行不能回扩，保持闸门原样。"""
    from dmsa.memory.kernel.span_types import SpanChoices, SpanOption
    from dmsa.memory.kernel.support_locate import SPAN_CHARS, _locate_verified, _verified

    result: dict[str, SpanChoices] = {}
    if not rows or not query.strip():
        return result
    for cid, (mid, rev) in _verified(db, scope, rows, known).items():
        text = str(rows[cid]["text"])
        loc = _locate_verified(text, query, mid, rev, SPAN_CHARS)
        if not loc.complete or len(loc.excerpt) >= len(text):
            continue
        short = SpanOption(loc, loc.excerpt, len(loc.excerpt), estimate_tokens(loc.excerpt))
        full = replace(loc, start=0, end=len(text), excerpt=text)
        long = SpanOption(full, text, len(text), estimate_tokens(text))
        result[cid] = SpanChoices("ok", short, long)
    return result
