"""证据之间的关系: 版本相容、明确引用、同源复述、冲突与组构建.

关系判定全部走确定性规则: 只有明确引用才建立依赖, 只有同源近重复才认定复述,
同名条款不因名字相同就被接成同一版本。
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

from dmsa.memory.kernel.evidence_models import EvidenceCandidate
from dmsa.memory.kernel.evidence_text import (
    REFERENCE_MARKERS,
    jaccard,
    mentions_with_marker,
)

# 组的宽度上限: 超过即视为无法成套交付。
MAX_GROUP_WIDTH = 4


@dataclass(frozen=True)
class GroupSeed:
    """组结构: 成员、是否自洽、不自洽的原因."""

    key: str
    members: tuple[str, ...]
    complete: bool
    reason: str


def intervals_overlap(left: EvidenceCandidate, right: EvidenceCandidate) -> bool:
    """两个生效期(左闭右开)是否相交."""
    if (
        left.valid_to is not None
        and right.valid_from is not None
        and right.valid_from >= left.valid_to
    ):
        return False
    return not (
        right.valid_to is not None
        and left.valid_from is not None
        and left.valid_from >= right.valid_to
    )

def compatible(left: EvidenceCandidate, right: EvidenceCandidate) -> bool:
    """版本与生效期都相容, 才允许放进同一个结论."""
    if left.revision and right.revision and left.revision != right.revision:
        return False
    return intervals_overlap(left, right)


def valid_at(candidate: EvidenceCandidate, moment: int) -> bool:
    """判断候选在给定时点是否处于有效期内."""
    if candidate.valid_from is not None and moment < candidate.valid_from:
        return False
    return not (candidate.valid_to is not None and moment >= candidate.valid_to)


def alias_map(candidates: Sequence[EvidenceCandidate]) -> dict[str, str]:
    """从候选自报的别名建别名到候选 ID 的映射; 别名不唯一时丢弃."""
    owners: dict[str, list[str]] = {}
    for candidate in candidates:
        for alias in candidate.aliases:
            owners.setdefault(alias, []).append(candidate.id)
    return {alias: ids[0] for alias, ids in owners.items() if len(ids) == 1}


def candidate_requires(
    candidate: EvidenceCandidate,
    index: Mapping[str, EvidenceCandidate],
    aliases: Mapping[str, str],
    markers: Sequence[str] = REFERENCE_MARKERS,
) -> frozenset[str]:
    """解析该候选明确引用到的其他候选.

    显式声明的 requires 即使指向不存在的候选也保留, 引用它的候选因此会被判成
    "缺少同批前提"; 别名引用只认唯一指向另一条候选、且版本与生效期相容的情况。
    """
    required = {target for target in candidate.requires if target != candidate.id}
    for alias, target in aliases.items():
        if target not in index or target == candidate.id:
            continue
        if not mentions_with_marker(candidate.text, alias, markers):
            continue
        other = index[target]
        if not compatible(candidate, other):
            continue
        required.add(target)
    return frozenset(required)


def requires_map(
    candidates: Sequence[EvidenceCandidate],
    aliases: Mapping[str, str] | None = None,
    markers: Sequence[str] = REFERENCE_MARKERS,
) -> dict[str, frozenset[str]]:
    """给出每条候选明确引用到的候选集合."""
    index = {candidate.id: candidate for candidate in candidates}
    resolved = alias_map(candidates) if aliases is None else dict(aliases)
    return {
        candidate.id: candidate_requires(candidate, index, resolved, markers)
        for candidate in candidates
    }


def duplicate_representatives(
    candidates: Sequence[EvidenceCandidate],
    threshold: float = 0.93,
) -> dict[str, str]:
    """同源近重复只保留一条代表; 跨源近重复不在这里删除.

    返回值为"被复述的候选 ID -> 代表候选 ID"。跨来源的复述属于独立证据,
    只能在取值时按冗余惩罚, 不能让独立来源凭空消失。
    """
    representatives: dict[str, str] = {}
    by_source: dict[str, list[EvidenceCandidate]] = {}
    for candidate in candidates:
        by_source.setdefault(candidate.source or candidate.id, []).append(candidate)
    for group in by_source.values():
        ordered = sorted(group, key=lambda item: (-item.score, len(item.text), item.id))
        for index, candidate in enumerate(ordered):
            for other in ordered[index + 1 :]:
                if jaccard(candidate.text, other.text) >= threshold:
                    representatives[other.id] = candidate.id
                    break
    return representatives


def conflict_pairs(
    candidates: Sequence[EvidenceCandidate],
    facets_by_id: Mapping[str, frozenset[str]],
    extra: Iterable[tuple[str, str]] = (),
) -> frozenset[tuple[str, str]]:
    """给出互相冲突的候选对.

    同一子问题被两条版本或生效期不相容的候选覆盖即构成冲突; 调用方额外
    声明的冲突对一并计入。
    """
    pairs: set[tuple[str, str]] = set()
    ordered = sorted(candidates, key=lambda item: item.id)
    for index, left in enumerate(ordered):
        for right in ordered[index + 1 :]:
            shared = (
                facets_by_id.get(left.id, frozenset()) & facets_by_id.get(right.id, frozenset())
            )
            if shared and not compatible(left, right):
                pairs.add((left.id, right.id))
    for first, second in extra:
        if first != second:
            pairs.add((first, second) if first < second else (second, first))
    return frozenset(pairs)


def dependency_closure(
    candidate_id: str,
    requires: Mapping[str, frozenset[str]],
    limit: int = MAX_GROUP_WIDTH,
) -> tuple[str, ...]:
    """给出该候选及其全部显式依赖, 超过宽度上限时截断."""
    seen: set[str] = set()
    stack = [candidate_id]
    while stack:
        current = stack.pop()
        if current in seen:
            continue
        seen.add(current)
        for target in sorted(requires.get(current, frozenset())):
            if target not in seen:
                stack.append(target)
    return tuple(sorted(seen))


def evaluate_group(
    members: Sequence[str],
    requires: Mapping[str, frozenset[str]],
    index: Mapping[str, EvidenceCandidate],
    conflicts: frozenset[tuple[str, str]],
) -> tuple[bool, str, tuple[str, ...]]:
    """判定一个组是否自洽, 给出原因与缺失的依赖."""
    member_set = set(members)
    missing: list[str] = []
    for member in members:
        for target in sorted(requires.get(member, frozenset())):
            if target not in member_set:
                missing.append(target)
    if missing:
        return False, "missing_dependency", tuple(sorted(set(missing)))
    for left in members:
        for right in members:
            if left == right:
                continue
            pair = (left, right) if left < right else (right, left)
            if pair in conflicts:
                return False, "conflict", ()
    for left in members:
        for right in members:
            if left == right:
                continue
            left_candidate = index.get(left)
            right_candidate = index.get(right)
            if left_candidate is None or right_candidate is None:
                return False, "missing_member", ()
            if not compatible(left_candidate, right_candidate):
                return False, "incompatible", ()
    return True, "complete", ()


def build_group_seeds(
    candidates: Sequence[EvidenceCandidate],
    requires: Mapping[str, frozenset[str]],
    conflicts: frozenset[tuple[str, str]],
    registered: Mapping[str, Sequence[str]] | None = None,
    max_group_width: int = MAX_GROUP_WIDTH,
) -> tuple[GroupSeed, ...]:
    """构建候选组: 依赖闭包组、已登记支持组与单条组."""
    index = {candidate.id: candidate for candidate in candidates}
    seeds: dict[str, GroupSeed] = {}

    def add(members: Sequence[str], reason_hint: str) -> None:
        ordered = tuple(sorted(set(members)))
        if not ordered:
            return
        key = "+".join(ordered)
        if key in seeds:
            return
        complete, reason, _ = evaluate_group(ordered, requires, index, conflicts)
        if not complete and reason == "complete":
            reason = reason_hint
        seeds[key] = GroupSeed(key, ordered, complete, reason)

    for candidate in candidates:
        closure = dependency_closure(candidate.id, requires, max_group_width)
        if len(closure) > 1:
            add(closure, "requires")
    for group_id, members in (registered or {}).items():
        known = [member for member in members if member in index]
        if known:
            add(known, f"registered:{group_id}")
    for candidate in candidates:
        add([candidate.id], "single")
    return tuple(sorted(seeds.values(), key=lambda seed: seed.key))
