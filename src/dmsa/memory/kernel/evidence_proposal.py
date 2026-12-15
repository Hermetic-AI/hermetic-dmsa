"""模型提案的校验: 模型只提名, 程序决定能不能用.

提案只允许三个字段: groups / duplicates / conflicts, 每个成员都是输入里的已知
编号。校验不通过时给出 reject 与原因; 提案基于旧版本时给出 discard; 通过时只
给 shadow_only —— 提案是提名, 不是正式支持证明, 也不登记成长期依赖。
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from dmsa.memory.kernel.evidence_models import EvidenceCandidate, EvidenceSetError

# 三种判定结果。shadow_only 只允许写影子记录, 不进入正式路径。
VERDICT_SHADOW_ONLY = "shadow_only"
VERDICT_REJECT = "reject"
VERDICT_DISCARD = "discard"

# 提案允许出现的字段, 多余字段一律拒绝。
PROPOSAL_FIELDS = ("groups", "duplicates", "conflicts")

# 组宽上限, 与在线选择器保持同一口径。
MAX_GROUP_WIDTH = 4

# 表名与版本标记: 中文场景里"某某表第 N 版"是版本与对象的直接线索。
_TABLE_RE = re.compile(r"[\u4e00-\u9fff]{2,6}表")
_VERSION_RE = re.compile(r"第\s*(\d+)\s*版")


@dataclass(frozen=True)
class SetProposal:
    """一次提案提名及其结构性问题."""

    groups: tuple[tuple[str, ...], ...]
    duplicates: tuple[tuple[str, ...], ...]
    conflicts: tuple[tuple[str, ...], ...]
    problems: tuple[str, ...] = ()


@dataclass(frozen=True)
class ProposalDecision:
    """提案的判定结果."""

    verdict: str
    reasons: tuple[str, ...]
    proposal: SetProposal | None
    accepted_groups: tuple[tuple[str, ...], ...] = ()


def table_tokens(text: str) -> tuple[str, ...]:
    """抽取正文里的表名标记, 例如「差旅乙表」."""
    return tuple(dict.fromkeys(_TABLE_RE.findall(text)))


def version_token(text: str) -> str | None:
    """抽取正文里的版本标记, 例如「第 2 版」."""
    match = _VERSION_RE.search(text)
    return match.group(1) if match else None


def _pairs(value: object, field: str, problems: list[str]) -> tuple[tuple[str, ...], ...]:
    """解析一个"编号数组的数组"字段."""
    if not isinstance(value, list):
        problems.append(f"{field} 必须是数组")
        return ()
    parsed: list[tuple[str, ...]] = []
    for item in value:
        if not isinstance(item, list) or not all(isinstance(member, str) for member in item):
            problems.append(f"{field} 的成员必须是编号数组")
            continue
        if not item:
            problems.append(f"{field} 不允许空组")
            continue
        parsed.append(tuple(item))
    return tuple(parsed)


def parse_proposal(
    payload: object,
    allowed_ids: Sequence[str],
    *,
    max_group_width: int = MAX_GROUP_WIDTH,
) -> SetProposal:
    """解析模型回包并记录结构性问题; 内容问题不抛异常, 交由判定层处理."""
    problems: list[str] = []
    if not isinstance(payload, Mapping):
        return SetProposal((), (), (), ("回包必须是对象",))
    unknown = sorted(set(payload) - set(PROPOSAL_FIELDS))
    for field in unknown:
        problems.append(f"未知字段: {field}")
    groups = _pairs(payload.get("groups", []), "groups", problems)
    duplicates = _pairs(payload.get("duplicates", []), "duplicates", problems)
    conflicts = _pairs(payload.get("conflicts", []), "conflicts", problems)
    allowed = set(allowed_ids)
    for field, pairs in (
        ("groups", groups),
        ("duplicates", duplicates),
        ("conflicts", conflicts),
    ):
        for pair in pairs:
            if len(set(pair)) != len(pair):
                problems.append(f"{field} 组内编号重复: {', '.join(pair)}")
            if len(pair) > max_group_width:
                problems.append(f"{field} 组宽超过上限 {max_group_width}: {', '.join(pair)}")
            for member in pair:
                if member not in allowed:
                    problems.append(f"{field} 引用了未知编号: {member}")
    return SetProposal(groups, duplicates, conflicts, tuple(problems))


def _same_source(left: EvidenceCandidate, right: EvidenceCandidate) -> bool:
    """判断两条候选是否同源复述."""
    return bool(left.source) and left.source == right.source


def _shares_table(left: set[str], right: set[str]) -> bool:
    """判断两段正文是否指向同一张表.

    中文正文里表名常带前置修饰("北京住宿适用差旅乙表"), 因此按后缀比较:
    较短的一方是较长一方的后缀且不少于三个字符时, 视为同一张表。
    """
    for first in left:
        for second in right:
            shorter, longer = (first, second) if len(first) <= len(second) else (second, first)
            if len(shorter) >= 3 and longer.endswith(shorter):
                return True
    return False


def _version_conflict(
    left: EvidenceCandidate,
    right: EvidenceCandidate,
) -> bool:
    """判断两条候选是否指向不同版本或不同表对象."""
    left_version = version_token(left.text)
    right_version = version_token(right.text)
    if left_version and right_version and left_version != right_version:
        return True
    left_tables = set(table_tokens(left.text))
    right_tables = set(table_tokens(right.text))
    if left_tables and right_tables and not _shares_table(left_tables, right_tables):
        return True
    return bool(left.revision and right.revision and left.revision != right.revision)


def _group_backed(
    members: Sequence[EvidenceCandidate],
    known_version: str | None,
) -> tuple[bool, str]:
    """核对提名组是否有一致的表对象与版本, 是否用了过期版本."""
    versions = {version_token(member.text) for member in members if version_token(member.text)}
    if len(versions) > 1:
        return False, "组的表版本不一致"
    tables = [set(table_tokens(member.text)) for member in members]
    tables = [item for item in tables if item]
    if tables:
        base = tables[0]
        for other in tables[1:]:
            if not _shares_table(base, other):
                return False, "组的表对象不一致"
    if known_version is not None:
        for member in members:
            version = version_token(member.text)
            if version and version != known_version:
                return False, f"过期表: {member.id} 指向第 {version} 版, 已知第 {known_version} 版"
    return True, ""


def validate_proposal(
    proposal: SetProposal,
    candidates: Mapping[str, EvidenceCandidate],
    *,
    submitted_revision: int | None = None,
    current_revision: int | None = None,
    known_version: str | None = None,
    max_group_width: int = MAX_GROUP_WIDTH,
) -> ProposalDecision:
    """核对编号、时序、可见性、同源复述与表版本, 给出判定."""
    if proposal.problems:
        return ProposalDecision(VERDICT_REJECT, proposal.problems, proposal)
    if (
        submitted_revision is not None
        and current_revision is not None
        and submitted_revision != current_revision
    ):
        return ProposalDecision(
            VERDICT_DISCARD,
            (
                f"提案基于版本 {submitted_revision}, 当前版本 {current_revision}, 丢弃",
            ),
            proposal,
        )
    reasons: list[str] = []
    for pair in proposal.duplicates:
        members = [candidates.get(member) for member in pair]
        if any(member is None for member in members):
            reasons.append(f"重复关系引用未知编号: {', '.join(pair)}")
            continue
        if not _same_source(members[0], members[1]):  # type: ignore[arg-type]
            reasons.append(f"重复关系不是同源复述: {', '.join(pair)}")
    for pair in proposal.conflicts:
        members = [candidates.get(member) for member in pair]
        if any(member is None for member in members):
            reasons.append(f"冲突关系引用未知编号: {', '.join(pair)}")
            continue
        if not _version_conflict(members[0], members[1]):  # type: ignore[arg-type]
            reasons.append(f"冲突关系无法核验: {', '.join(pair)}")
    accepted: list[tuple[str, ...]] = []
    for group in proposal.groups:
        members = [candidates.get(member) for member in group]
        if any(member is None for member in members):
            reasons.append(f"组引用未知编号: {', '.join(group)}")
            continue
        resolved = [member for member in members if member is not None]
        if any(not member.visible for member in resolved):
            reasons.append(f"组包含不可见证据: {', '.join(group)}")
            continue
        if any(not member.active for member in resolved):
            reasons.append(f"组包含已失效证据: {', '.join(group)}")
            continue
        if len(group) > max_group_width:
            reasons.append(f"组宽超过上限 {max_group_width}: {', '.join(group)}")
            continue
        backed, reason = _group_backed(resolved, known_version)
        if not backed:
            reasons.append(f"{reason}: {', '.join(group)}")
            continue
        accepted.append(group)
    if reasons:
        return ProposalDecision(VERDICT_REJECT, tuple(reasons), proposal)
    return ProposalDecision(VERDICT_SHADOW_ONLY, (), proposal, tuple(accepted))


def require_mapping(value: object) -> Mapping[str, object]:
    """确保回包是对象, 否则按结构问题拒绝而不是崩溃."""
    if not isinstance(value, Mapping):
        raise EvidenceSetError("proposal payload must be a mapping")
    return value
