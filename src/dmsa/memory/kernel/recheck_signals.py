"""复查触发规则: 从首轮候选自身识别冲突、修订指针、引用缺失与失效标志.

只读取候选文本与元数据, 不触库, 不猜测标准答案; 输出有界的补查目标列表,
供 :func:`dmsa.memory.kernel.recheck.plan_recheck` 组装成一次查询计划。
"""

from __future__ import annotations

import re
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
    RecheckRow,
    RecheckTarget,
)
from dmsa.memory.kernel.scope_guards import guard_conflicts
from dmsa.memory.kernel.support_revision import query_context

MAX_SIGNALS = 8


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
    if not terms and not candidate.clause:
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


_LINK = re.compile(
    r"(?:参见|详见|另见|见|为准|依据|参照|依照|按|后续|以|see\b|refer to|revised by|superseded by)",
    re.I,
)
_DEFINITION = re.compile(
    r"^\s*(?:修订(?:通知)?|例外(?:表)?|revision|exception)?\s*"
    r"([A-Z]{1,3}-?\d{1,4})\s*[:：,，]\s*\S",
    re.I,
)


def is_pointer(body: str, identifier: str) -> bool:
    """编号定义不是对自己的引用，单独出现的编号仍可作为查询入口。"""
    if body.strip(" 。.") == identifier:
        return True
    definition = _DEFINITION.match(body)
    if definition and definition[1].casefold() == identifier.casefold():
        return False
    return bool(
        _LINK.search(body)
        or (
            (identifier in revision_ids(body) or identifier in exception_ids(body))
            and not numeric_values(body)
            and not has_replacement_marker(body)
        )
    )


def scope_of(text: str) -> frozenset[tuple[str, str]]:
    """日期和编号可以在地域前面，逐子句取条件。"""
    return frozenset(
        pair
        for part in re.split(r"[,，：:\n]", evidence_body(text))
        for pair in query_context(part)
    )


def same_scope(left: RecheckCandidate, right: RecheckCandidate) -> bool:
    """同一键不能把不同地区、不同条件下的条款混为同一修订。"""
    return same_clause(left.text, right.text, left.clause, right.clause) and (
        scope_of(left.text) == scope_of(right.text)
    )


def existing_successor(
    older: RecheckCandidate, candidates: Sequence[RecheckCandidate]
) -> RecheckCandidate | None:
    """只有同范围、较新且明确替换的可见来源才能让旧值让位。"""
    body = evidence_body(older.text)
    linked = has_revision_hint(body) or (bare_ids(body) and _LINK.search(body))
    if not linked or not numeric_values(body):
        return None
    return max(
        (
            other
            for other in candidates
            if other.revision > older.revision
            and not (other.disputed or other.unsupported or other.revoked or other.superseded)
            and has_replacement_marker(other.text)
            and numeric_values(other.text)
            and same_scope(older, other)
            and (not bare_ids(body) or bool(bare_ids(body) & bare_ids(other.text)))
        ),
        key=lambda item: item.revision,
        default=None,
    )


def collect_targets(
    candidates: Sequence[RecheckCandidate],
    keys: Sequence[RecheckKey],
    signals: list[str],
    targets: list[RecheckTarget],
    *,
    query: str = "",
) -> None:
    """已有证据交装包，纯状态争议交闸门，只沿未解决的引用或修订检索。"""
    registered = {key.key: key for key in keys}
    visible = [
        c for c in candidates if not (c.revoked or c.superseded or c.unsupported or c.disputed)
    ]
    bodies = [evidence_body(c.text) for c in visible]
    defined = {
        i.casefold()
        for body in bodies
        for i in bare_ids(body)
        if not is_pointer(body, i)
        and (numeric_values(body) or _DEFINITION.match(body) or has_replacement_marker(body))
    }
    context = query_context(query)
    for candidate in candidates[:MAX_SIGNALS]:
        if candidate.revoked or candidate.superseded:
            signals.append(SIGNAL_OBSOLETE)
        if candidate.unsupported:
            signals.append(SIGNAL_UNSUPPORTED)
        if candidate.disputed:
            signals.append(SIGNAL_DISPUTED)
        if candidate not in visible:
            continue
        body = evidence_body(candidate.text)
        if guard_conflicts(tuple(scope_of(body)), context):
            continue
        ids = bare_ids(body) | revision_ids(body) | exception_ids(body)
        for identifier in sorted(ids):
            key = registered.get(identifier)
            if identifier.casefold() in defined or not is_pointer(body, identifier):
                continue
            reference = identifier in exception_ids(body)
            signals.append(SIGNAL_REFERENCE if reference else SIGNAL_REVISION)
            targets.append(
                RecheckTarget(
                    "reference" if reference else "pointer",
                    identifier,
                    key.terms if key and key.terms else (identifier,),
                    source_ids=(candidate.source_id,),
                    max_revision=key.revision if key else None,
                )
            )
        if ids:
            continue
        if has_revision_hint(body):
            if any(
                other.revision > candidate.revision
                and numeric_values(other.text)
                and same_scope(candidate, other)
                for other in visible
            ):
                continue
            signals.append(SIGNAL_REVISION)
            target = _clause_target(candidate)
            if target:
                targets.append(target)
        elif has_exception_marker(body) and _LINK.search(body):
            phrase = exception_phrase(body)
            if phrase and not any(phrase in b and not _LINK.search(b) for b in bodies):
                signals.append(SIGNAL_REFERENCE)
                targets.append(
                    RecheckTarget("reference", phrase, (phrase,), source_ids=(candidate.source_id,))
                )
    if any(not ordered_by_revision(pair) for pair in conflict_pairs(visible[:MAX_SIGNALS])):
        signals.append(SIGNAL_CONFLICT)


def requires_revision(item: RecheckCandidate) -> frozenset[str]:
    """仅值明确让位于具名修订时，禁止在目标不可见后回落到旧值。"""
    body = evidence_body(item.text)
    if not numeric_values(body) or not re.search(
        r"为准|已失效|已废止|已作废|superseded by|revised by|no longer", body, re.I
    ):
        return frozenset()
    return frozenset(
        identifier
        for identifier in bare_ids(body) - exception_ids(body)
        if is_pointer(body, identifier)
    )


def revision_constraints(
    candidates: Sequence[RecheckCandidate],
    rows: Sequence[RecheckRow],
) -> tuple[set[str], dict[str, str]]:
    """把已有更正和新查到的更正都视为必要来源。只覆盖部分条件的更新保留通则。"""
    excluded: set[str] = set()
    needed: dict[str, str] = {}
    for old in candidates:
        if old.superseded or old.disputed:
            continue
        keys = requires_revision(old)
        if not keys and not has_revision_hint(old.text):
            continue
        successor = existing_successor(old, candidates)
        if successor:
            excluded.add(old.source_id)
            needed[successor.source_id] = successor.text
            continue
        if not keys:
            continue
        # 更窄的范围只能说明局部例外，不证明一般条款失效。
        partial = any(row.key in keys and scope_of(old.text) < scope_of(row.text) for row in rows)
        if not partial:
            excluded.add(old.source_id)
    return excluded, needed


def fits_link(pointer: str, query: str, row: RecheckRow) -> bool:
    """编号只负责定位。显式数值主体须与指针或问句相符，省略主体时沿用指针。"""
    if row.revoked or row.superseded:
        return False
    if row.key not in bare_ids(row.key):
        return row.key.casefold() in row.text.casefold()
    if row.key not in bare_ids(row.text) or is_pointer(evidence_body(row.text), row.key):
        return False
    context = re.sub(r"[，,的\s]|修订|是多少|多少", "", pointer + "。" + query)
    if not re.search(r"[\u4e00-\u9fff]{2}", context) or not numeric_values(row.text):
        return True
    head = re.split(r"\d+(?![\d年月日])", row.text.replace(row.key, " "), maxsplit=1)[0]
    head = re.sub(
        r"修订通知|修订|例外表?|上限|限额|额度|金额|标准|调整为|改为|改成|每[人次月日天晚]|年起",
        " ",
        head.replace("的", ""),
    )
    topics = re.findall(r"[\u4e00-\u9fff]{2,}", head.rstrip("为是已现 "))
    return all(term in context for term in topics)
