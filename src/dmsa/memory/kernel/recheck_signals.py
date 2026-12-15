"""复查触发规则: 从首轮候选自身识别冲突、修订指针、引用缺失与失效标志.

只读取候选文本与元数据, 不触库, 不猜测标准答案; 输出有界的补查目标列表,
供 :func:`dmsa.memory.kernel.recheck.plan_recheck` 组装成一次查询计划。
"""

from __future__ import annotations

from collections.abc import Sequence

from dmsa.memory.kernel.recheck_text import (
    bare_ids,
    evidence_body,
    exception_ids,
    exception_phrase,
    has_exception_marker,
    has_replacement_marker,
    has_revision_hint,
    numeric_values,
    revision_ids,
    same_clause,
    scope_terms,
)
from dmsa.memory.kernel.recheck_types import (
    SIGNAL_CONFLICT,
    SIGNAL_DISPUTED,
    SIGNAL_OBSOLETE,
    SIGNAL_REFERENCE,
    SIGNAL_REVISION,
    SIGNAL_UNSUPPORTED,
    RecheckCandidate,
    RecheckKey,
    RecheckTarget,
)


def conflict_pairs(
    candidates: Sequence[RecheckCandidate],
) -> list[tuple[RecheckCandidate, RecheckCandidate]]:
    """返回同范围且取值或表述相反、需要版本或补查才能排先后的候选对."""
    pairs: list[tuple[RecheckCandidate, RecheckCandidate]] = []
    for index, left in enumerate(candidates):
        for right in candidates[index + 1 :]:
            if left.source_id == right.source_id:
                continue
            if not same_clause(left.text, right.text, left.clause, right.clause):
                continue
            values_left, values_right = numeric_values(left.text), numeric_values(right.text)
            differ = bool(values_left and values_right and set(values_left) != set(values_right))
            replaced = has_replacement_marker(evidence_body(left.text)) or has_replacement_marker(
                evidence_body(right.text)
            )
            if differ or replaced:
                pairs.append((left, right))
    return pairs


def ordered_by_revision(pair: tuple[RecheckCandidate, RecheckCandidate]) -> bool:
    """判断冲突是否已被写入版本排出先后; 是则属于排序/状态问题而非证据缺口."""
    left, right = pair
    newest, oldest = (left, right) if left.revision >= right.revision else (right, left)
    return newest.revision > oldest.revision and not newest.superseded and not newest.revoked


def ordering_inverted(
    pair: tuple[RecheckCandidate, RecheckCandidate],
    candidates: Sequence[RecheckCandidate],
) -> bool:
    """判断较旧的值是否排在较新的值之前; 是则只是排序错, 交 03/05 调整."""
    left, right = pair
    newest, oldest = (left, right) if left.revision >= right.revision else (right, left)
    order = {candidate.source_id: index for index, candidate in enumerate(candidates)}
    return order[oldest.source_id] < order[newest.source_id]


def _clause_target(candidate: RecheckCandidate) -> RecheckTarget | None:
    """把一条候选改写成同范围补查目标; 没有可用检索词时返回 None."""
    terms = scope_terms(candidate.text)
    if not terms:
        return None
    subject, _, relation = candidate.clause.partition("|")
    return RecheckTarget(
        kind="clause",
        key=candidate.clause or "|".join(terms),
        terms=terms,
        subject=subject,
        relation=relation,
        source_ids=(candidate.source_id,),
    )


def _reference_target(candidate: RecheckCandidate) -> RecheckTarget | None:
    """把条款引用缺失改写成引用补查目标; 有编号时按编号找, 否则按例外词找."""
    body = evidence_body(candidate.text)
    for identifier in sorted(exception_ids(body)):
        return RecheckTarget(
            kind="reference",
            key=identifier,
            terms=(identifier,),
            source_ids=(candidate.source_id,),
        )
    phrase = exception_phrase(body)
    if not phrase:
        return None
    return RecheckTarget(
        kind="reference",
        key=phrase,
        terms=(phrase,),
        source_ids=(candidate.source_id,),
    )


def _pointer_targets(
    candidate: RecheckCandidate, keys: Sequence[RecheckKey]
) -> tuple[list[RecheckTarget], bool]:
    """从候选正文提取修订/引用编号, 返回目标与是否出现修订提示语."""
    body = evidence_body(candidate.text)
    refs = exception_ids(body)
    revisions = revision_ids(body) - refs
    bare = bare_ids(body) - refs - revisions
    registered = {key.key: key for key in keys}
    targets: list[RecheckTarget] = []
    for identifier in sorted(refs):
        terms = registered[identifier].terms if identifier in registered else (identifier,)
        targets.append(
            RecheckTarget(
                kind="reference",
                key=identifier,
                terms=terms,
                source_ids=(candidate.source_id,),
            )
        )
    for identifier in sorted(revisions | bare):
        terms = registered[identifier].terms if identifier in registered else (identifier,)
        targets.append(
            RecheckTarget(
                kind="pointer",
                key=identifier,
                terms=terms,
                source_ids=(candidate.source_id,),
            )
        )
    return targets, has_revision_hint(body)


def collect_targets(
    candidates: Sequence[RecheckCandidate],
    keys: Sequence[RecheckKey],
    signals: list[str],
    targets: list[RecheckTarget],
) -> None:
    """按「失效 → 修订指针 → 引用缺失 → 未决冲突」的顺序收集有界目标."""
    obsolete = [candidate for candidate in candidates if candidate.superseded or candidate.revoked]
    if obsolete:
        signals.append(SIGNAL_OBSOLETE)
        target = _clause_target(obsolete[0])
        if target is not None:
            targets.append(target)
    unsupported = [candidate for candidate in candidates if candidate.unsupported]
    if unsupported:
        signals.append(SIGNAL_UNSUPPORTED)
        target = _clause_target(unsupported[0])
        if target is not None:
            targets.append(target)
    disputed = [candidate for candidate in candidates if candidate.disputed]
    if disputed:
        signals.append(SIGNAL_DISPUTED)
        target = _clause_target(disputed[0])
        if target is not None:
            targets.append(target)
    pointer_found = False
    hint_found = False
    for candidate in candidates:
        if candidate.superseded or candidate.revoked:
            continue
        pointers, hinted = _pointer_targets(candidate, keys)
        if pointers:
            pointer_found = True
            targets.extend(pointers)
        elif hinted:
            hint_found = True
            target = _clause_target(candidate)
            if target is not None:
                targets.append(target)
    if pointer_found or hint_found:
        signals.append(SIGNAL_REVISION)
    reference_gap = (
        len(candidates) == 1
        and not targets
        and has_exception_marker(evidence_body(candidates[0].text))
    )
    if reference_gap:
        target = _reference_target(candidates[0])
        if target is not None:
            signals.append(SIGNAL_REFERENCE)
            targets.append(target)
    open_pairs = [pair for pair in conflict_pairs(candidates) if not ordered_by_revision(pair)]
    if open_pairs:
        signals.append(SIGNAL_CONFLICT)
        # 冲突双方已被判定为同一条款, 只取其中一条的范围词做一次收窄查询。
        target = _clause_target(open_pairs[0][0])
        if target is not None:
            targets.append(target)
