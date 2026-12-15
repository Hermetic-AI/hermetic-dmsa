"""在已授权原文中执行消歧、条件扩展与预算装配（方向 04 内部算法）。

散文路径：多处同名命中先按标题提示与限定句提示消歧，再从目标句向前
收集同小节的标题、生效日期与适用主体，向后保留否定、例外与关联范围，
遇到不相关条款停止；超预算时按"否定 > 日期 > 主体 > 标题"整句装配并
如实标记不完整，绝不把句子截成反义。代码路径：用 AST 区分同名符号所属
类，保留行段元数据，不读取实时工作区。
"""

from __future__ import annotations

from dmsa.memory.kernel.span_segments import (
    HEADING,
    SENTENCE,
    Segment,
    qualifier_flags,
    section_bounds,
    symbol_spans,
)
from dmsa.memory.kernel.span_types import (
    REASON_AMBIGUOUS,
    REASON_ANCHOR_MISSING,
    REASON_BUDGET_INCOMPLETE,
    REASON_BUDGET_INSUFFICIENT,
    REASON_OK,
    Budget,
    SpanAnchor,
    SpanLocation,
    refuse,
)

# 必要限定的装配优先级：否定/例外 > 日期/生效 > 主体/范围 > 标题。
_PRIORITY_NEGATION = 0
_PRIORITY_DATE = 1
_PRIORITY_SUBJECT = 2
_PRIORITY_HEADING = 3


def find_all(text: str, quote: str) -> tuple[tuple[int, int], ...]:
    """目标引文在原文中的全部逐字命中区间（可能为空）。"""
    spans: list[tuple[int, int]] = []
    pos = text.find(quote)
    while pos != -1:
        spans.append((pos, pos + len(quote)))
        pos = text.find(quote, pos + 1)
    return tuple(spans)


def _containing_sentence(segments: tuple[Segment, ...], pos: int) -> Segment | None:
    """包含偏移 pos 的句子；落在句间空白时取下一句。"""
    for seg in segments:
        if seg.kind == SENTENCE and seg.start <= pos < seg.end:
            return seg
    for seg in segments:
        if seg.kind == SENTENCE and seg.start > pos:
            return seg
    return None


def _target_segment(
    segments: tuple[Segment, ...], span: tuple[int, int], text: str
) -> Segment | None:
    """目标句：覆盖引文首尾所在句子的合并分段。"""
    first = _containing_sentence(segments, span[0])
    last = _containing_sentence(segments, max(span[1] - 1, span[0]))
    if first is None and last is None:
        return None
    start = span[0] if first is None else first.start
    end = span[1] if last is None else max(last.end, span[1])
    section = first.section if first is not None else last.section if last else -1
    return Segment(SENTENCE, start, end, text[start:end], section)


def _disambiguate(
    text: str,
    segments: tuple[Segment, ...],
    occurrences: tuple[tuple[int, int], ...],
    anchor: SpanAnchor,
    bounds: dict[int, tuple[int, int]],
) -> Segment | None:
    """多处同名命中时按标题提示与限定句提示消歧；无法唯一时返回 None。"""
    kept = list(occurrences)
    headings = {seg.section: seg for seg in segments if seg.kind == HEADING}

    def section_of(span: tuple[int, int]) -> int:
        sentence = _containing_sentence(segments, span[0])
        return sentence.section if sentence is not None else -1

    hint = anchor.heading_hint.strip()
    if hint and len(kept) > 1:
        narrowed = [
            span
            for span in kept
            if hint in headings.get(section_of(span), Segment(HEADING, 0, 0, "", -1)).text
        ]
        kept = narrowed or kept
    hints = [q.strip() for q in anchor.qualifiers if q.strip()]
    if hints and len(kept) > 1:

        def has_all(span: tuple[int, int]) -> bool:
            lo, hi = bounds.get(section_of(span), (0, len(text)))
            return all(text.find(q, lo, hi) != -1 for q in hints)

        narrowed = [span for span in kept if has_all(span)]
        kept = narrowed or kept
    if len(kept) == 1:
        return _target_segment(segments, kept[0], text)
    return None


def _desired_segments(
    text: str,
    segments: tuple[Segment, ...],
    target: Segment,
    anchor: SpanAnchor,
    bounds: dict[int, tuple[int, int]],
) -> list[tuple[int, int, Segment]]:
    """目标句之外的必要限定候选：(优先级, 距目标距离, 分段)。

    向前在同一小节内收集标题、生效日期与适用主体；向后逐句保留否定、
    例外与关联范围，遇到第一条不相关条款停止。调用方点名的限定句提示
    仅在同小节内生效，找不到时不引入跨节内容。
    """
    desired: dict[int, tuple[int, int, Segment]] = {}
    target_end = target.end

    def priority_of(neg: bool, date: bool, subj: bool) -> int:
        return (
            _PRIORITY_NEGATION if neg else _PRIORITY_DATE if date else _PRIORITY_SUBJECT
        )

    def add(seg: Segment, priority: int) -> None:
        distance = (
            target.start - seg.end if seg.end <= target.start else seg.start - target_end
        )
        prior = desired.get(seg.start)
        if prior is None or priority < prior[0]:
            desired[seg.start] = (priority, max(distance, 0), seg)

    for seg in segments:
        if seg.kind != SENTENCE or seg.section != target.section:
            continue
        if seg.start < target_end and seg.end > target.start:
            continue  # 目标句自身（引文可能跨句）
        neg, date, subj = qualifier_flags(seg.text)
        if seg.start < target.start:
            if neg or date or subj:
                add(seg, priority_of(neg, date, subj))
        elif seg.start >= target_end:
            if not (neg or date or subj):
                break  # 向后遇到不相关条款，停止扩展
            add(seg, priority_of(neg, date, subj))
    for seg in segments:
        if seg.kind == HEADING and seg.section == target.section:
            add(seg, _PRIORITY_HEADING)
    sec_start, sec_end = bounds.get(target.section, (0, len(text)))
    for hint in anchor.qualifiers:
        stripped = hint.strip()
        if not stripped:
            continue
        pos = text.find(stripped, sec_start, sec_end)
        if pos == -1:
            continue
        sentence = _containing_sentence(segments, pos)
        if sentence is not None and not (
            sentence.start < target_end and sentence.end > target.start
        ):
            add(sentence, _PRIORITY_NEGATION)
    return list(desired.values())


def _pack(
    text: str,
    source_id: str,
    revision: int,
    cover: tuple[int, int],
    target: Segment,
    heading: str,
    included: list[Segment],
    missing: list[Segment],
) -> SpanLocation:
    """装配成功结果：excerpt 与原文逐字核验，整句粒度。"""
    included_sorted = sorted(included, key=lambda seg: seg.start)
    qualifiers = tuple(seg.text for seg in included_sorted if seg.start != target.start)
    missing_texts = tuple(seg.text for seg in sorted(missing, key=lambda seg: seg.start))
    start, end = cover
    complete = not missing
    return SpanLocation(
        source_id, revision, start, end, text[start:end], complete,
        REASON_OK if complete else REASON_BUDGET_INCOMPLETE,
        heading=heading, qualifiers=qualifiers, missing=missing_texts,
    )


def prose_location(
    text: str,
    segments: tuple[Segment, ...],
    occurrences: tuple[tuple[int, int], ...],
    anchor: SpanAnchor,
    budget: Budget,
    *,
    source_id: str,
    revision: int,
) -> SpanLocation:
    """散文与通知类文本的定位：消歧、条件扩展、预算内整句装配。"""
    limit, cost = budget
    bounds = section_bounds(segments, len(text))
    target = _disambiguate(text, segments, occurrences, anchor, bounds)
    if target is None:
        return SpanLocation(
            source_id, revision, 0, 0, "", False, REASON_AMBIGUOUS, candidates=occurrences
        )
    heading_seg = next(
        (seg for seg in segments if seg.kind == HEADING and seg.section == target.section),
        None,
    )
    heading = heading_seg.text if heading_seg is not None else ""
    desired = _desired_segments(text, segments, target, anchor, bounds)
    if cost(text) <= limit:
        return _pack(
            text,
            source_id,
            revision,
            (0, len(text)),
            target,
            heading,
            [target, *(seg for _, _, seg in desired)],
            [],
        )
    if cost(text[target.start : target.end]) > limit:
        return SpanLocation(
            source_id, revision, 0, 0, "", False, REASON_BUDGET_INSUFFICIENT,
            heading=heading, candidates=((target.start, target.end),),
        )
    cover_s, cover_e = target.start, target.end
    included, missing = [target], []
    for _priority, _distance, seg in sorted(desired, key=lambda item: (item[0], item[1])):
        trial = (min(cover_s, seg.start), max(cover_e, seg.end))
        if cost(text[trial[0] : trial[1]]) <= limit:
            cover_s, cover_e = trial
            included.append(seg)
        else:
            missing.append(seg)
    return _pack(text, source_id, revision, (cover_s, cover_e), target, heading, included, missing)


def symbol_location(
    text: str,
    anchor: SpanAnchor,
    budget: Budget,
    *,
    source_id: str,
    revision: int,
) -> SpanLocation:
    """Python 历史代码的符号定位：区分同名所属类，保留行段元数据。"""
    limit, cost = budget
    matches = symbol_spans(text, anchor.symbol)
    if not matches:
        return refuse(source_id, revision, REASON_ANCHOR_MISSING)
    hint = anchor.heading_hint.strip()
    if hint and len(matches) > 1:
        narrowed = [
            match
            for match in matches
            if match.name == f"{hint}.{anchor.symbol.strip()}"
            or match.name.split(".", 1)[0] == hint
        ]
        matches = tuple(narrowed) if narrowed else matches
    if len(matches) > 1:
        return SpanLocation(
            source_id, revision, 0, 0, "", False, REASON_AMBIGUOUS,
            candidates=tuple((m.start, m.end) for m in matches),
        )
    chosen = matches[0]
    if cost(text[chosen.start : chosen.end]) > limit:
        return SpanLocation(
            source_id, revision, 0, 0, "", False, REASON_BUDGET_INSUFFICIENT,
            symbol=chosen.name, candidates=((chosen.start, chosen.end),),
        )
    return SpanLocation(
        source_id, revision, chosen.start, chosen.end, text[chosen.start : chosen.end],
        True, REASON_OK, symbol=chosen.name,
        first_line=chosen.first_line, last_line=chosen.last_line,
    )
