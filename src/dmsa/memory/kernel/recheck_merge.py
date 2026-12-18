"""候选合并与记账。预计交付顺序与最终可见来源分开统计。"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Sequence
from dataclasses import dataclass, field

from dmsa.memory.coding.models import CodingMemoryValidationError
from dmsa.memory.kernel.recheck import (
    LookupOutcome,
    RecheckBudget,
    RecheckCandidate,
    RecheckDecision,
    RecheckKey,
    RecheckLookup,
    RecheckRow,
    lookup_once,
    plan_recheck,
)
from dmsa.memory.kernel.recheck_signals import is_pointer, same_scope
from dmsa.memory.kernel.recheck_text import (
    bare_ids,
    evidence_body,
    has_replacement_marker,
    numeric_values,
    same_clause,
)

_WHITESPACE = re.compile(r"\s+")


def content_digest(text: str) -> str:
    """生成与空白无关的正文摘要, 用于同源复述去重."""
    normalized = _WHITESPACE.sub(" ", text).strip()
    return hashlib.sha256(normalized.encode("utf8")).hexdigest()


@dataclass(frozen=True)
class MergedItem:
    """合并后的一条候选: 原文与来源不变, 只额外标注来源与角色."""

    source_id: str
    text: str
    score: float = 0.0
    revision: int = 0
    origin: str = "first_pass"
    role: str = "effective"

    def to_dict(self) -> dict[str, object]:
        """返回可序列化的候选摘要."""
        return {
            "source_id": self.source_id,
            "revision": self.revision,
            "origin": self.origin,
            "role": self.role,
        }


@dataclass(frozen=True)
class MergeResult:
    """一次合并的结果与收益计数; ``changed`` 表示最终候选顺序是否真的变了."""

    ordered: tuple[MergedItem, ...]
    first_pass_ids: tuple[str, ...] = ()
    added_ids: tuple[str, ...] = ()
    delivered_ids: tuple[str, ...] = ()
    duplicates: int = 0
    suppressed_ids: tuple[str, ...] = ()
    superseded_ids: tuple[str, ...] = ()
    corrections: int = 0
    conflicts: tuple[tuple[str, str], ...] = ()
    changed: bool = False

    def to_dict(self) -> dict[str, object]:
        """返回可序列化的合并摘要。"""
        return {**vars(self), "ordered": [item.to_dict() for item in self.ordered]}


@dataclass(frozen=True)
class RecheckReport:
    """一次完整复查(计划 → 一次取证 → 合并)的可复算记录."""

    decision: RecheckDecision
    outcome: LookupOutcome = field(default_factory=lambda: LookupOutcome(attempted=False, rows=()))
    merge: MergeResult = field(default_factory=lambda: MergeResult(ordered=()))

    @property
    def stop_reason(self) -> str:
        """返回停止原因: 未触发、额度耗尽、无新增或失败都单列."""
        if not self.decision.should_lookup:
            return self.decision.reason
        if not self.outcome.attempted:
            return self.outcome.reason
        if self.outcome.error:
            return f"lookup_failed:{self.outcome.error}"
        if self.merge.added_ids:
            return "evidence_added"
        if self.merge.suppressed_ids:
            return "suppressed_only"
        return "duplicate_only" if self.outcome.returned_rows else "no_new_evidence"

    def diagnostic(self, final_ids: Sequence[str]) -> dict[str, object]:
        """最终可见性必须来自实际响应，不能用候选的预计排序推算。"""
        return {
            "decision": self.decision.to_dict(),
            "outcome": self.outcome.to_dict(),
            "first_ids": self.merge.first_pass_ids,
            "added_ids": self.merge.added_ids,
            "suppressed_ids": self.merge.suppressed_ids,
            "sources": [
                r.to_dict() for r in self.outcome.rows if r.source_id in self.merge.added_ids
            ],
            "visible_added_ids": [i for i in final_ids if i in self.merge.added_ids],
            "duplicates": self.merge.duplicates,
            "stop_reason": self.stop_reason,
        }

    def to_dict(self) -> dict[str, object]:
        """返回可序列化、可重算的复查报告。"""
        return {
            "decision": self.decision.to_dict(),
            "outcome": self.outcome.to_dict(),
            "merge": self.merge.to_dict(),
            "stop_reason": self.stop_reason,
        }


def _row_candidate(row: RecheckRow) -> RecheckCandidate:
    """把补查来源转成候选视图; 失效标志随行带过来, 不在这里做判定."""
    return RecheckCandidate(
        source_id=row.source_id,
        text=row.text,
        revision=row.revision,
        clause=row.clause,
        superseded=row.superseded,
        revoked=row.revoked,
    )


def _supersedes(correction: RecheckCandidate, older: RecheckCandidate) -> bool:
    """补查来源是否在同一范围上以更晚版本给出不同取值."""
    if older.disputed or older.superseded or correction.revision <= older.revision:
        return False
    if not same_scope(correction, older) or not has_replacement_marker(correction.text):
        return False
    new_values = set(numeric_values(correction.text))
    old_values = set(numeric_values(older.text))
    return bool(new_values and old_values and new_values != old_values)


def merge_evidence(
    first_pass: Sequence[RecheckCandidate],
    rows: Sequence[RecheckRow],
    *,
    limit: int = 0,
) -> MergeResult:
    """合并首轮候选与补查来源, 返回有序候选、去重计数与冲突对.

    ``limit`` 大于零时给出前 ``limit`` 条的 ``delivered_ids``, 用于在相同最终
    条数下比较「补查/不补查」; 合并本身不做字符或 token 裁剪。
    """
    if type(limit) is not int or limit < 0:
        raise CodingMemoryValidationError("limit must be a nonnegative integer")
    base: list[RecheckCandidate] = []
    first_pass_ids: list[str] = []
    seen_ids: set[str] = set()
    digests: set[str] = set()
    for candidate in first_pass:
        if candidate.source_id in seen_ids:
            continue
        seen_ids.add(candidate.source_id)
        digests.add(content_digest(candidate.text))
        first_pass_ids.append(candidate.source_id)
        base.append(candidate)
    extras: list[RecheckCandidate] = []
    duplicates = 0
    suppressed: list[str] = []
    for row in rows:
        if (
            row.kind in ("pointer", "reference")
            and row.key in bare_ids(row.key)
            and (row.key not in bare_ids(row.text) or is_pointer(evidence_body(row.text), row.key))
        ):
            suppressed.append(row.source_id)
            continue
        candidate = _row_candidate(row)
        if candidate.revoked or candidate.superseded:
            suppressed.append(candidate.source_id)
            continue
        if candidate.source_id in seen_ids or content_digest(candidate.text) in digests:
            duplicates += 1
            continue
        seen_ids.add(candidate.source_id)
        digests.add(content_digest(candidate.text))
        extras.append(candidate)
    extras.sort(key=lambda item: (-item.revision, item.source_id))
    superseded: list[str] = []
    corrections: list[RecheckCandidate] = []
    conflicts: list[tuple[str, str]] = []
    appended: list[MergedItem] = []
    for extra in extras:
        replaced = [older for older in base if _supersedes(extra, older)]
        if replaced:
            corrections.append(extra)
            for older in replaced:
                if older.source_id not in superseded:
                    superseded.append(older.source_id)
            continue
        rivals = [
            older
            for older in base
            if same_clause(extra.text, older.text, extra.clause, older.clause)
            and numeric_values(extra.text)
            and numeric_values(older.text)
            and set(numeric_values(extra.text)) != set(numeric_values(older.text))
        ]
        conflicts.extend((extra.source_id, older.source_id) for older in rivals)
        appended.append(
            MergedItem(
                source_id=extra.source_id,
                text=extra.text,
                score=extra.score,
                revision=extra.revision,
                origin="extra",
                role="conflict_limited" if rivals else "appended",
            )
        )
    ordered: list[MergedItem] = [
        MergedItem(
            source_id=extra.source_id,
            text=extra.text,
            score=extra.score,
            revision=extra.revision,
            origin="extra",
            role="correction",
        )
        for extra in corrections
    ]
    for candidate in base:
        if candidate.source_id in superseded:
            continue
        ordered.append(
            MergedItem(
                source_id=candidate.source_id,
                text=candidate.text,
                score=candidate.score,
                revision=candidate.revision,
                origin="first_pass",
                role="effective",
            )
        )
    ordered.extend(appended)
    added = [item.source_id for item in ordered if item.origin == "extra"]
    ordered_ids = tuple(item.source_id for item in ordered)
    delivered = ordered_ids[:limit] if limit else ordered_ids
    return MergeResult(
        ordered=tuple(ordered),
        first_pass_ids=tuple(first_pass_ids),
        added_ids=tuple(added),
        delivered_ids=tuple(delivered),
        duplicates=duplicates,
        suppressed_ids=tuple(dict.fromkeys(suppressed)),
        superseded_ids=tuple(superseded),
        corrections=len(corrections),
        conflicts=tuple(dict.fromkeys(conflicts)),
        changed=ordered_ids != tuple(first_pass_ids),
    )


def recheck_candidates(
    query: str,
    candidates: Sequence[RecheckCandidate],
    lookup: RecheckLookup,
    *,
    budget: RecheckBudget | None = None,
    known_rev: int | None = None,
    valid_at: str | None = None,
    keys: Sequence[RecheckKey] = (),
    limit: int = 0,
    already_rechecked: bool = False,
) -> RecheckReport:
    """独立复查入口: 计划 → 最多一次只读取证 → 候选合并.

    返回完整报告(决策、消耗、合并计数与停止原因)。未触发时不调用 ``lookup``,
    因此关闭开关等价于直接使用首轮候选。
    """
    decision = plan_recheck(
        query,
        candidates,
        budget=budget,
        known_rev=known_rev,
        valid_at=valid_at,
        keys=keys,
        already_rechecked=already_rechecked,
    )
    outcome = lookup_once(lookup, decision, budget=budget)
    merge = merge_evidence(candidates, outcome.rows, limit=limit)
    return RecheckReport(decision=decision, outcome=outcome, merge=merge)
