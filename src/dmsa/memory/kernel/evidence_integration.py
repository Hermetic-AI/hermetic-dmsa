"""接线适配器: 把真实检索结果变成候选, 再产出可交付的证据块.

本模块只做数据搬运与组装, 不改动共享的检索入口与装包流程: 05 在自己的
``build_hits`` 尾部调用 :func:`build_evidence_block`, 拿到一段经过复核的正文。
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from dmsa.memory.coding.models import SearchHit
from dmsa.memory.kernel.evidence_models import (
    EvidenceBudget,
    EvidenceCandidate,
    FacetSpec,
    RenderReport,
    SelectionPlan,
)
from dmsa.memory.kernel.evidence_render import repair_rendered, validate_rendered
from dmsa.memory.kernel.evidence_sets import select_sets
from dmsa.memory.kernel.evidence_text import guard_sentences, required_sentences

# 默认交付预算: 与装包器的默认上限一致, 作为只读常量复用。
DEFAULT_BUDGET = EvidenceBudget()

# 装包器写出的来源头是一串 key=value, 这里按同一口径读回来。
_HEADER_FIELD_RE = re.compile(r"(\w+)=([^\s\]]+)")


@dataclass(frozen=True)
class EvidenceBlock:
    """一段经过复核的证据正文及其方案."""

    plan: SelectionPlan
    text: str
    report: RenderReport


def parse_header(content: str) -> tuple[dict[str, str], str]:
    """拆出来源头字段与正文; 没有来源头时按整段正文处理."""
    lines = content.splitlines()
    if not lines or not lines[0].startswith("["):
        return {}, content
    fields = dict(_HEADER_FIELD_RE.findall(lines[0]))
    body = "\n".join(lines[1:]) if len(lines) > 1 else ""
    return fields, body


def _span(fields: Mapping[str, str]) -> tuple[int, int] | None:
    """从来源头的 chars 字段取出原文字符区间."""
    raw = fields.get("chars", "")
    if ":" not in raw:
        return None
    start, _, end = raw.partition(":")
    try:
        return (int(start), int(end))
    except ValueError:
        return None


def hit_to_candidate(
    hit: SearchHit,
    specs: Sequence[FacetSpec] = (),
    *,
    visible: bool = True,
    active: bool = True,
) -> EvidenceCandidate:
    """把一条检索命中的交付文本还原成候选."""
    fields, body = parse_header(hit.content)
    text = body or hit.content
    facets = frozenset(spec.facet for spec in specs if any(k in text for k in spec.keywords))
    return EvidenceCandidate(
        id=hit.id,
        text=text,
        source=fields.get("message", ""),
        score=hit.score,
        facets=facets,
        guards=guard_sentences(text),
        required_spans=required_sentences(text, specs, facets),
        revision=fields.get("rev", ""),
        date=fields.get("date", ""),
        span=_span(fields),
        visible=visible,
        active=active,
    )


def candidates_from_hits(
    hits: Sequence[SearchHit],
    specs: Sequence[FacetSpec] = (),
    *,
    visible_ids: Sequence[str] | None = None,
    active_ids: Sequence[str] | None = None,
) -> tuple[EvidenceCandidate, ...]:
    """把一批检索命中批量还原成候选, 可按 ID 覆盖可见性与有效性."""
    visible = set(visible_ids) if visible_ids is not None else None
    active = set(active_ids) if active_ids is not None else None
    return tuple(
        hit_to_candidate(
            hit,
            specs,
            visible=True if visible is None else hit.id in visible,
            active=True if active is None else hit.id in active,
        )
        for hit in hits
    )


def build_evidence_block(
    candidates: Sequence[EvidenceCandidate],
    *,
    specs: Sequence[FacetSpec] = (),
    budget: EvidenceBudget = DEFAULT_BUDGET,
    registered_groups: Mapping[str, Sequence[str]] | None = None,
    valid_at: int | None = None,
    prefer_revision: str | None = None,
    repair: bool = True,
) -> EvidenceBlock:
    """选出证据组合, 渲染成正文并复核; 可选地把被裁坏的残句撤掉."""
    plan = select_sets(
        candidates,
        specs=specs,
        budget=budget,
        registered_groups=registered_groups,
        valid_at=valid_at,
        prefer_revision=prefer_revision,
    )
    text = plan.rendered
    report = validate_rendered(text, plan)
    if repair and not report.ok:
        text, report = repair_rendered(text, plan, report)
    return EvidenceBlock(plan=plan, text=text, report=report)
