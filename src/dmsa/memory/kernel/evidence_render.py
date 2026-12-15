"""证据的渲染与最终正文复核.

渲染口径与装包器保持一致: 每条证据带来源头, 组之间用固定分隔; 复核阶段检查
裁剪之后必要原句、否定与限制条件是否仍然可见, 残句会被标记为不可交付。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from dmsa.memory.coding.budget import estimate_tokens
from dmsa.memory.kernel.evidence_models import (
    EvidenceCandidate,
    MemberCheck,
    RenderReport,
    SelectionPlan,
)
from dmsa.memory.kernel.evidence_text import guard_sentences

# 组内与组之间的分隔符, 计费时一并计入。
SEPARATOR = "\n\n"

# 覆盖边界说明: 必需子问题没有全部覆盖时必须出现在正文里。
MISSING_ANNOTATION = "[覆盖边界] 未覆盖子问题: "

# 证据边界说明: 缺少同批必要前提时必须出现在该条证据里。
BOUNDARY_NOTE = "[证据边界] 缺少同批必要前提: "


def candidate_header(candidate: EvidenceCandidate) -> str:
    """构造来源头: 候选 ID、来源、版本、生效期、日期与原文字符区间."""
    header = f"[id={candidate.id}"
    if candidate.source:
        header += f" source={candidate.source}"
    if candidate.revision:
        header += f" rev={candidate.revision}"
    if candidate.date:
        header += f" date={candidate.date}"
    if candidate.valid_from is not None or candidate.valid_to is not None:
        header += f" valid={candidate.valid_from}..{candidate.valid_to}"
    if candidate.span is not None:
        header += f" span={candidate.span[0]}:{candidate.span[1]}"
    return header + "]"


def boundary_note(missing: Sequence[str]) -> str:
    """构造缺少必要前提时的边界说明."""
    return BOUNDARY_NOTE + ", ".join(missing)


def missing_annotation(labels: Sequence[str]) -> str:
    """构造必需子问题未覆盖时的覆盖边界说明."""
    return MISSING_ANNOTATION + ", ".join(labels)


def render_candidate(candidate: EvidenceCandidate, note: str = "") -> str:
    """渲染单条证据: 来源头 + 原文正文 + 可选边界说明."""
    parts = [candidate_header(candidate), candidate.text.strip()]
    if note:
        parts.append(note)
    return "\n".join(parts)


def render_members(
    candidates: Sequence[EvidenceCandidate],
    notes: Mapping[str, str] | None = None,
) -> str:
    """按顺序渲染一组证据, 组内用固定分隔符."""
    blocks = [
        render_candidate(candidate, (notes or {}).get(candidate.id, ""))
        for candidate in candidates
    ]
    return SEPARATOR.join(blocks)


def cost_of(text: str) -> tuple[int, int]:
    """返回文本的字符数与估算 token 数."""
    return len(text), estimate_tokens(text)


def _parse_block_id(line: str) -> str | None:
    """从来源头行解析候选 ID; 非来源头返回 None."""
    if not line.startswith("[id="):
        return None
    rest = line[len("[id=") :]
    end = len(rest)
    for index, char in enumerate(rest):
        if char in " ]":
            end = index
            break
    return rest[:end]


def split_blocks(text: str) -> list[tuple[str, list[str]]]:
    """按来源头把正文切成块, 便于定位与移除单条证据."""
    blocks: list[tuple[str, list[str]]] = []
    current_id: str | None = None
    current: list[str] = []
    for line in text.splitlines():
        block_id = _parse_block_id(line)
        if block_id is not None:
            if current_id is not None:
                blocks.append((current_id, current))
            current_id = block_id
            current = [line]
            continue
        if current_id is not None:
            current.append(line)
    if current_id is not None:
        blocks.append((current_id, current))
    return blocks


def effective_guards(candidate: EvidenceCandidate) -> tuple[str, ...]:
    """返回该候选必须保留的否定与限制原句."""
    if candidate.guards:
        return candidate.guards
    return guard_sentences(candidate.text)


def effective_spans(candidate: EvidenceCandidate) -> tuple[str, ...]:
    """返回该候选必须保留的核心原句; 未指定时退回整段正文."""
    if candidate.required_spans:
        return candidate.required_spans
    return (candidate.text.strip(),)


def check_members(
    rendered: str,
    candidates: Sequence[EvidenceCandidate],
    degraded_notes: Mapping[str, str] | None = None,
) -> tuple[MemberCheck, ...]:
    """逐条核对候选在正文里是否仍然可见且完整."""
    notes = degraded_notes or {}
    checks: list[MemberCheck] = []
    for candidate in candidates:
        visible = f"id={candidate.id}" in rendered
        missing_spans = tuple(span for span in effective_spans(candidate) if span not in rendered)
        missing_guards = tuple(
            guard for guard in effective_guards(candidate) if guard not in rendered
        )
        note = notes.get(candidate.id, "")
        missing_note = bool(note) and note not in rendered
        checks.append(
            MemberCheck(
                candidate_id=candidate.id,
                visible=visible,
                missing_spans=missing_spans,
                missing_guards=missing_guards,
                missing_note=missing_note,
            )
        )
    return tuple(checks)


def _group_status(
    groups: Sequence[tuple[str, tuple[str, ...]]],
    checks: Sequence[MemberCheck],
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """按成员核对结果区分完整组与残缺组."""
    by_id = {check.candidate_id: check for check in checks}
    complete: list[str] = []
    broken: list[str] = []
    for key, members in groups:
        intact = True
        for member in members:
            check = by_id.get(member)
            if check is None or not check.visible or check.missing_spans or check.missing_guards:
                intact = False
                break
        (complete if intact else broken).append(key)
    return tuple(complete), tuple(broken)


def validate_rendered(rendered: str, plan: SelectionPlan) -> RenderReport:
    """核对最终正文: 必要原句、否定限制与覆盖边界说明是否仍然可见."""
    notes = {item.candidate_id: item.note for item in plan.degraded}
    checks = check_members(rendered, plan.delivered, notes)
    groups = [(group.key, group.members) for group in plan.groups]
    complete, broken = _group_status(groups, checks)
    reasons: list[str] = []
    for check in checks:
        if not check.visible:
            reasons.append(f"{check.candidate_id}: 来源头不可见")
        for _span in check.missing_spans:
            reasons.append(f"{check.candidate_id}: 必要原句被裁剪")
        for _guard in check.missing_guards:
            reasons.append(f"{check.candidate_id}: 否定或限制条件被裁剪")
        if check.missing_note:
            reasons.append(f"{check.candidate_id}: 证据边界说明被裁剪")
    if plan.missing_facets:
        annotation = plan.annotation or missing_annotation(plan.missing_labels)
        if annotation not in rendered:
            reasons.append("未覆盖子问题的边界说明缺失")
            broken = tuple(dict.fromkeys((*broken, "coverage")))
    ok = not reasons
    return RenderReport(
        ok=ok,
        members=checks,
        complete_groups=complete,
        broken_groups=broken,
        reasons=tuple(reasons),
    )


def repair_rendered(
    rendered: str,
    plan: SelectionPlan,
    report: RenderReport,
) -> tuple[str, RenderReport]:
    """移除会反转含义的残句, 返回修好的正文与复核结果.

    被裁坏的成员整块撤除, 不改写任何原文; 因撤除而失去同批前提的幸存成员会补上
    证据边界说明, 完整组被拆散时补上覆盖边界说明, 让留下的部分依据仍然带边界。
    """
    broken = set(report.broken_member_ids())
    if not broken:
        return rendered, report
    dropped = {member for group in plan.groups for member in group.members if member in broken}
    survivors = [candidate for candidate in plan.delivered if candidate.id not in dropped]
    survivor_ids = {candidate.id for candidate in survivors}
    requires = {member: tuple(targets) for member, targets in plan.requires}
    notes: dict[str, str] = {}
    for candidate in survivors:
        missing = tuple(sorted(set(requires.get(candidate.id, ())) - survivor_ids))
        if missing:
            notes[candidate.id] = boundary_note(missing)
    kept: list[str] = []
    for block_id, lines in split_blocks(rendered):
        if block_id in dropped:
            continue
        kept.extend(lines)
        note = notes.get(block_id, "")
        if note:
            kept.append(note)
    text = "\n".join(kept)
    while "\n\n\n" in text:
        text = text.replace("\n\n\n", "\n\n")
    surviving_groups = [
        group
        for group in plan.groups
        if group.complete and not (set(group.members) & dropped)
    ]
    surviving_coverage = frozenset().union(
        *(group.facets for group in surviving_groups)
    ) if surviving_groups else frozenset()
    lost = plan.covered_facets - surviving_coverage
    annotations: list[str] = []
    if plan.missing_facets:
        annotations.append(plan.annotation or missing_annotation(plan.missing_labels))
    if lost:
        labels = dict(plan.facet_labels)
        annotations.append(
            missing_annotation([labels.get(facet, facet) for facet in sorted(lost)])
        )
    for annotation in annotations:
        if annotation not in text:
            text = f"{text}{SEPARATOR}{annotation}" if text else annotation
    checks = check_members(text, survivors, notes)
    groups = [
        (group.key, tuple(member for member in group.members if member in survivor_ids))
        for group in plan.groups
    ]
    complete, broken_groups = _group_status(
        [(key, members) for key, members in groups if members], checks
    )
    reasons: list[str] = []
    for check in checks:
        if not check.visible:
            reasons.append(f"{check.candidate_id}: 来源头不可见")
        for _span in check.missing_spans:
            reasons.append(f"{check.candidate_id}: 必要原句被裁剪")
        for _guard in check.missing_guards:
            reasons.append(f"{check.candidate_id}: 否定或限制条件被裁剪")
        if check.missing_note:
            reasons.append(f"{check.candidate_id}: 证据边界说明被裁剪")
    for annotation in annotations:
        if annotation not in text:
            reasons.append("覆盖边界说明缺失")
            broken_groups = tuple(dict.fromkeys((*broken_groups, "coverage")))
    return text, RenderReport(
        ok=not reasons,
        members=checks,
        complete_groups=complete,
        broken_groups=broken_groups,
        reasons=tuple(reasons),
    )
