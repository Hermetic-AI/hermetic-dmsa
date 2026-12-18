"""02 在首轮闸门之后补充切片。事实表只用于定位，所有原件统一进入装包。"""

from __future__ import annotations

import sqlite3
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace

from dmsa.errors import DMSAError
from dmsa.memory.coding.budget import estimate_tokens
from dmsa.memory.coding.models import SearchHit, SearchPolicy
from dmsa.memory.coding.ranking import QueryFeatures
from dmsa.memory.coding.recheck_lookup import SqliteRecheckLookup, first_pass_rows
from dmsa.memory.coding.storage import CodingStore
from dmsa.memory.kernel.evidence_render import SEPARATOR
from dmsa.memory.kernel.recheck import finish_read, lookup_once, plan_recheck
from dmsa.memory.kernel.recheck_links import prefer_definition
from dmsa.memory.kernel.recheck_merge import RecheckReport, merge_evidence
from dmsa.memory.kernel.recheck_signals import fits_link, revision_constraints, same_scope, scope_of
from dmsa.memory.kernel.recheck_text import bare_ids, has_replacement_marker, numeric_values
from dmsa.memory.kernel.recheck_types import RecheckBudget, RecheckCandidate
from dmsa.memory.kernel.scope_guards import guard_conflicts
from dmsa.memory.kernel.support_gate import DISPUTED, GateResult
from dmsa.memory.kernel.support_policy_gate import policy_gate
from dmsa.memory.kernel.support_revision import query_context
from dmsa.memory.kernel.support_state import SupportContext
from dmsa.observability import get_logger, observe_count

_logger = get_logger(__name__)

STEP = 1e-3
CORRECTION = "correction"


@dataclass(frozen=True)
class DeliveryLimits:
    """沿旧交接位置传递最终复核所需的限额和失效来源，不传额外正文。"""

    max_tokens: int
    excluded: frozenset[str] = frozenset()
    required: tuple[tuple[str, str], ...] = ()
    allowed_ids: frozenset[str] | None = None
    report: RecheckReport | None = None
    epoch: int | None = None


@dataclass(frozen=True)
class CandidateSet:
    """交给装包器的名次、特征与本次查询的诊断。"""

    ranks: dict[str, float]
    features: QueryFeatures
    extra_hits: tuple[tuple[str, SearchHit], ...] | DeliveryLimits = ()
    report: RecheckReport | None = None


def _candidates(
    db: sqlite3.Connection,
    scope: str,
    ordered: Sequence[str],
    ranks: Mapping[str, float],
    gate: GateResult,
    *,
    context: SupportContext | None = None,
) -> tuple[tuple[RecheckCandidate, ...], dict[str, str]]:
    """按首轮 ID 批量装配，隐藏行不得提供引用或参与判断。"""
    ctx = context or SupportContext(scope)
    rows = first_pass_rows(db, scope, ordered, ctx)
    invalid: set[str] = set()
    texts: dict[str, str] = {}
    revisions: dict[str, int] = {}
    clauses: dict[str, set[str]] = {}
    for row in rows:
        item = row["id"]
        texts[item] = gate.rewrites[item][2] if item in gate.rewrites else row["text"]
        revisions[item] = row["revision"]
        if row["body"] and row["body"] not in texts[item]:
            continue
        # 同键自动替换仍须沿旧引用定位；显式撤销、过期、被替换的更正不可用。
        stale_rule = row["state"] == "replaced" and has_replacement_marker(texts[item])
        if stale_rule or row["expired"] or row["state"] in ("stale", "revoked"):
            invalid.add(item)
        elif row["subject"]:
            clauses.setdefault(item, set()).add(f"{row['subject']}|{row['relation']}")
    for item in invalid:
        texts.pop(item)
    found = []
    for item in ordered:
        if item not in texts or item in gate.dropped:
            continue
        keys = clauses.get(item, set())
        text = texts[item]
        if text.strip():
            found.append(
                RecheckCandidate(
                    item,
                    text,
                    ranks[item],
                    revisions[item],
                    next(iter(keys)) if len(keys) == 1 else "",
                    superseded=item in gate.rewrites,
                    disputed=DISPUTED in gate.notes.get(item, ""),
                )
            )
    return tuple(found), texts


def recheck_stage(
    store: CodingStore,
    scope: str,
    query: str,
    ranks: dict[str, float],
    features: QueryFeatures,
    gate: GateResult,
    *,
    policy: SearchPolicy,
    valid_at: str | None,
    known_rev: int | None,
    top_k: int,
    allowed_ids: frozenset[str] | None = None,
    epoch: int | None = None,
    budget: RecheckBudget | None = None,
) -> CandidateSet:
    """一次计划与批查。先过同一读取闸门，再决定更正关系和候选优先级。"""
    ctx = SupportContext(scope, valid_at, known_rev, bool(policy.scope_revision), query)
    day = ctx.day
    current = store.revision(scope)
    if epoch is None:
        epoch = current
    allowed = {
        i for i in ranks if i not in gate.dropped and (allowed_ids is None or i in allowed_ids)
    }
    ordered = sorted(allowed, key=lambda i: (-ranks[i], i))
    if not ordered and allowed_ids is None and not ranks and epoch == current:
        return CandidateSet({}, features, DeliveryLimits(policy.max_tokens))
    if not ordered or epoch != current:
        return CandidateSet(
            {}, features, DeliveryLimits(policy.max_tokens, allowed_ids=frozenset())
        )
    candidates, texts = _candidates(store.db, scope, ordered, ranks, gate, context=ctx)
    lookup = SqliteRecheckLookup(
        store, scope, allowed_ids=allowed_ids, epoch=epoch, seen_ids=(*ranks, *gate.dropped)
    )
    decision = plan_recheck(query, candidates, budget=budget, known_rev=ctx.known_rev, valid_at=day)
    outcome = lookup_once(lookup, decision)
    extras = outcome.rows
    checked = GateResult()
    if extras:
        try:
            checked = policy_gate(
                store.db,
                scope,
                [r.source_id for r in extras],
                policy=policy,
                query=query,
                valid_at=day,
                known_rev=ctx.known_rev,
            )
        except (sqlite3.Error, DMSAError) as exc:
            outcome = replace(outcome, error=type(exc).__name__, reason="gate_failed", rows=())
            checked = GateResult(frozenset(r.source_id for r in extras))
    outcome = finish_read(outcome, epoch_changed=store.revision(scope) != epoch)
    if outcome.error == "EpochChanged":
        report = RecheckReport(
            replace(decision, query="", targets=(), action="stop", reason="epoch_changed"),
            replace(outcome, targets=()),
        )
        return CandidateSet(
            {}, features, DeliveryLimits(policy.max_tokens, allowed_ids=frozenset()), report
        )
    admitted = []
    definitions: dict[str, set[str]] = {}
    context = query_context(query)
    links = {t.key: t.source_ids for t in decision.targets if t.kind != "clause"}
    origins = {c.source_id: c for c in candidates}
    for row in outcome.rows:
        item = row.source_id
        if item in checked.dropped or DISPUTED in checked.notes.get(item, ""):
            continue
        if item in checked.rewrites:
            start, end, text = checked.rewrites[item]
            if not text.strip():
                continue
            row = replace(row, text=text, start=row.start + start, end=row.start + end, clause="")
        conditions = tuple(scope_of(row.text))
        if (
            row.kind == "clause"
            and row.clause
            and not any(
                same_scope(origins[i], RecheckCandidate(item, row.text, clause=row.clause))
                for t in decision.targets
                if t.key == row.key
                for i in t.source_ids
            )
        ):
            continue
        if guard_conflicts(context, conditions) or any(
            guard_conflicts(tuple(scope_of(origins[i].text)), conditions)
            for i in links.get(row.key, ())
        ):
            continue
        if row.kind in ("pointer", "reference"):
            if not all(fits_link(origins[i].text, query, row) for i in links[row.key]):
                continue
            if row.key in bare_ids(row.key):
                definitions.setdefault(row.key, set()).add(row.text.strip())
        admitted.append(row)
    # 同号多解时不猜测，拒绝项仍交下游排除。
    admitted = [r for r in admitted if len(definitions.get(r.key, ())) <= 1]
    merge = merge_evidence(candidates, admitted, limit=top_k)
    rejected = {r.source_id for r in extras} - {r.source_id for r in admitted}
    if rejected:
        merge = replace(merge, suppressed_ids=(*merge.suppressed_ids, *sorted(rejected)))
    safe_rows = tuple(row for row in admitted if row.source_id in merge.added_ids)
    report = RecheckReport(decision, replace(outcome, rows=safe_rows), merge)
    excluded, needed = revision_constraints(candidates, safe_rows)
    excluded.update(allowed - texts.keys())
    excluded.update(merge.superseded_ids, merge.suppressed_ids)
    adjusted = {i: ranks[i] for i in ordered if i in texts and i not in excluded}
    prefer_definition(candidates, query, adjusted, excluded, top_k)
    top, bottom = ranks[ordered[0]], ranks[ordered[-1]]
    required = list(needed.items())
    sources = {row.source_id: links.get(row.key, ()) for row in admitted}
    for index, extra in enumerate(i for i in merge.ordered if i.origin == "extra"):
        # 显式链接继承指针的召回分数，仅首条的直接引用或同范围更正获得优先。
        anchors = sources[extra.source_id]
        priority = extra.role == CORRECTION or ordered[0] in anchors
        # 只有一个名额时，已解析的纯引用让位于条款。仍允许作为组内前提被核验。
        if top_k == 1 and numeric_values(extra.text):
            for origin in anchors:
                if not numeric_values(origins[origin].text):
                    adjusted.pop(origin, None)
        inherited = max((ranks[i] for i in anchors), default=0.0)
        adjusted[extra.source_id] = (
            top + inherited + STEP / (index + 1) if priority else bottom - STEP * (index + 1)
        )
        required.append((extra.source_id, extra.text))
    observe_count("dmsa.recheck.added", len(merge.added_ids))
    limits = DeliveryLimits(
        policy.max_tokens,
        frozenset(excluded) | gate.dropped | checked.dropped,
        tuple(required),
        allowed_ids,
        report,
        epoch,
    )
    return CandidateSet(adjusted, features, limits, report)


def merge_fact_hits(
    hits: list[SearchHit],
    extra_hits: Sequence[tuple[str, SearchHit]] | DeliveryLimits,
    top_k: int,
    max_chars: int,
    max_tokens: int | None = None,
) -> list[SearchHit]:
    """对完整渲染文本结算。兼容旧调用的更正优先；新路径只复核已装包的结果。"""
    delivery = extra_hits
    required: dict[str, str] = {}
    if isinstance(extra_hits, DeliveryLimits):
        limits = extra_hits
        max_tokens = limits.max_tokens if max_tokens is None else min(max_tokens, limits.max_tokens)
        required = dict(limits.required)
        hits = [
            h
            for h in hits
            if h.id not in limits.excluded
            and (limits.allowed_ids is None or h.id in limits.allowed_ids)
        ]
        extra_hits = ()
    elif not extra_hits and max_tokens is None:
        return hits
    priority = [h for role, h in extra_hits if role == CORRECTION]
    tail = [h for role, h in extra_hits if role != CORRECTION]
    merged: list[SearchHit] = []
    seen: set[str] = set()
    text = ""
    for hit in (*priority, *hits, *tail):
        if len(merged) >= top_k:
            break
        if hit.id in seen or (hit.id in required and required[hit.id] not in hit.content):
            continue
        block = SEPARATOR + hit.content if merged else hit.content
        if max_chars > 0 and len(text) + len(block) > max_chars:
            continue
        rendered = text + block
        if max_tokens is not None and estimate_tokens(rendered) > max_tokens:
            continue
        merged.append(hit)
        seen.add(hit.id)
        text = rendered
    if isinstance(delivery, DeliveryLimits) and delivery.report:
        _logger.debug(
            "recheck.packed",
            epoch=delivery.epoch,
            **delivery.report.diagnostic([h.id for h in merged]),
        )
    if required:
        observe_count("dmsa.recheck.visible_added", sum(h.id in required for h in merged))
    return merged
