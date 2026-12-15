"""把上游的消息记录适配成证据候选.

适配层只做字段搬运与确定性派生: 核心原句与否定限制从句正文里切出来, 子问题
按关键词落到候选上。它不决定哪些候选要一起交付, 也不使用任何评测答案。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from dmsa.memory.kernel.evidence_models import EvidenceCandidate, EvidenceSetError, FacetSpec
from dmsa.memory.kernel.evidence_text import (
    facet_hits,
    guard_sentences,
    required_sentences,
)


def _text(value: object) -> str:
    """取出文本字段, 缺省为空串."""
    return value if isinstance(value, str) else ""


def _optional_int(value: object) -> int | None:
    """取出可选整数字段."""
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


def _score(value: object) -> float:
    """取出相关性分数; 非数值按 0 处理."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0.0
    return float(value)


def _span(value: object) -> tuple[int, int] | None:
    """取出原文字符区间(左闭右开)."""
    if not isinstance(value, (tuple, list)) or len(value) != 2:
        return None
    start, end = value
    if isinstance(start, bool) or isinstance(end, bool):
        return None
    if not isinstance(start, int) or not isinstance(end, int):
        return None
    if start < 0 or end < start:
        return None
    return (start, end)


def candidate_from_message(
    record: Mapping[str, object],
    specs: Sequence[FacetSpec] = (),
) -> EvidenceCandidate:
    """把一条上游消息记录适配成证据候选.

    记录里可直接给出 id、text、source、score、revision、valid_from/valid_to、
    date、span、visible、active、aliases 与 requires; 未给出的核心原句与否定
    限制从句按正文派生。
    """
    identifier = _text(record.get("id")).strip()
    text = _text(record.get("text"))
    if not identifier or not text.strip():
        raise EvidenceSetError("record must carry nonempty id and text")
    facets = facet_hits(text, specs)
    requires = record.get("requires")
    aliases = record.get("aliases")
    return EvidenceCandidate(
        id=identifier,
        text=text,
        source=_text(record.get("source")),
        score=_score(record.get("score")),
        facets=facets,
        requires=frozenset(requires) if isinstance(requires, (list, tuple, set)) else frozenset(),
        guards=guard_sentences(text),
        required_spans=required_sentences(text, specs, facets),
        aliases=tuple(aliases) if isinstance(aliases, (list, tuple)) else (),
        revision=_text(record.get("revision")),
        valid_from=_optional_int(record.get("valid_from")),
        valid_to=_optional_int(record.get("valid_to")),
        date=_text(record.get("date")),
        span=_span(record.get("span")),
        visible=bool(record.get("visible", True)),
        active=bool(record.get("active", True)),
    )


def candidates_from_messages(
    records: Sequence[Mapping[str, object]],
    specs: Sequence[FacetSpec] = (),
) -> tuple[EvidenceCandidate, ...]:
    """把一批上游消息记录适配成证据候选, 顺序与输入一致."""
    return tuple(candidate_from_message(record, specs) for record in records)
