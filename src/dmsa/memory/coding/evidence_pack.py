"""证据装包: 邻居与关系扩展、限额冗余、预算裁剪与结构化定位信息."""

from __future__ import annotations

from collections.abc import Container, Mapping
from dataclasses import replace

from dmsa.memory.coding.applicability import qualify
from dmsa.memory.coding.budget import estimate_tokens
from dmsa.memory.coding.code_anchors import anchor_summary
from dmsa.memory.coding.episode_store import REL_SUPERSEDED_BY
from dmsa.memory.coding.episodes import SUPERSEDED_OUTCOME
from dmsa.memory.coding.evidence_expand import _expand
from dmsa.memory.coding.models import SearchHit, SearchPolicy
from dmsa.memory.coding.packing import select_evidence
from dmsa.memory.coding.prepack_trial import reorder
from dmsa.memory.coding.ranking import is_stale_write
from dmsa.memory.coding.skeleton import extract_skeleton
from dmsa.memory.coding.snapshot import RepoSnapshot, stale_anchors
from dmsa.memory.coding.storage import CodingStore
from dmsa.memory.coding.temporal import AsOf
from dmsa.memory.coding.time_order import sort_expanded
from dmsa.memory.coding.truncate import fit_text
from dmsa.memory.coding.trust import STATE_DISPUTED, STATE_EVICTED
from dmsa.memory.coding.trust_store import states_map
from dmsa.memory.kernel.evidence_render import SEPARATOR
from dmsa.memory.kernel.evidence_render import source_header as _header
from dmsa.memory.kernel.evidence_scope import notice_row
from dmsa.memory.kernel.history_chain import history_chain
from dmsa.memory.kernel.root_cause import root_cause_note
from dmsa.memory.kernel.search_trace import mark
from dmsa.memory.kernel.selector import BUG
from dmsa.memory.kernel.slots import evidence_slots
from dmsa.memory.kernel.support_gate import GateResult
from dmsa.memory.kernel.support_policy_gate import policy_gate, prepare_rows
from dmsa.memory.kernel.support_sets import (
    Delivery,
    Options,
    Resolver,
    _choose_lengths,
    _groups,
    _registered,
    extra_ids,
    pack_sets,
    relevant_rows,
    resolve_lengths,
)


def build_hits(
    store: CodingStore,
    user_id: str,
    ordered: list[str],
    ranks: dict[str, float],
    top_k: int,
    policy: SearchPolicy,
    snapshot: RepoSnapshot | None = None,
    as_of: AsOf | None = None,
    *,
    query: str = "",
    notes: dict[str, str] | None = None,
    valid_at: str | None = None,
    allowed_ids: Container[str] | None = None,
    receipts: list[Delivery] | None = None,
    focus: Mapping[str, str] | None = None,
    notices: frozenset[str] = frozenset(),
    choices: Options | Resolver | None = None,
) -> list[SearchHit]:
    """扩展后按限额、冗余与预算装包，并附带结构化定位与骨架信息."""
    seeds = [m for m in ordered if allowed_ids is None or m in allowed_ids]
    expanded = _expand(store, user_id, seeds, ranks, policy, as_of, allowed_ids)
    known = as_of.revision if as_of else None
    original = set(expanded)
    claims = bool(policy.scope_revision)
    core_only = claims and policy.support_state and not (policy.recheck or policy.source_span)
    proofs = (
        _registered(store.db, user_id, expanded, known, valid_at, query=query, claims=claims)
        if expanded and policy.support_state and policy.evidence_sets
        else {}
    )
    for cid in extra_ids(proofs, original):
        if allowed_ids is not None and cid not in allowed_ids:
            continue
        expanded.append(cid)
        ranks[cid] = 0.0
    mark("expand", expanded)
    rows = store.rows_by_ids(user_id, tuple(expanded), as_of)
    excluded = {
        chunk
        for chunk, state in states_map(store.db, user_id, tuple(expanded)).items()
        if state in (STATE_EVICTED, STATE_DISPUTED)
    }
    gate: GateResult | None = None
    if policy.support_state or policy.scope_revision:
        gate = policy_gate(
            store.db,
            user_id,
            tuple(str(row["id"]) for row in rows),
            policy=policy,
            query=query,
            valid_at=valid_at,
            known_rev=known,
        )
        excluded |= gate.dropped
        if gate.notes:
            notes = {**(notes or {}), **gate.notes}
    multi = bool(policy.source_span and (policy.evidence_sets or choices is not None))
    base = replace(policy, source_span=0) if multi else policy
    by_id = prepare_rows(store.db, user_id, rows, gate, policy=base, query=query, known_rev=known)
    sort_expanded(expanded, ranks, seeds)
    ranked: list[tuple[str, float, Mapping[str, object]]] = []
    for cid in expanded:
        row = by_id.get(cid)
        if row is None or cid in excluded or row["outcome"] == "legacy_unverified":
            continue
        body = str(row["text"])
        if policy.experience_weight and is_stale_write(body):
            continue
        if policy.lineage_window == 0 and str(row["outcome"]) == SUPERSEDED_OUTCOME:
            continue
        item = notice_row(user_id, row, notices)
        item["resolved_focus"] = bool(focus and focus.get(cid) == body)
        ranked.append((cid, ranks[cid], item))
    stale_messages = {
        message_id
        for message_id, head in store.message_prefixes(
            user_id, tuple(str(item[2]["message_id"]) for item in ranked)
        ).items()
        if is_stale_write(head)
    }
    ranked = [entry for entry in ranked if str(entry[2]["message_id"]) not in stale_messages]
    if policy.applicability and query:
        ranked = qualify(query, ranked)
    substantive = [item for item in ranked if not item[2].get("diagnostic_only")]
    ids = tuple(item[0] for item in ranked)
    mark("ranking", ids)
    anchors = store.anchors_by_ids(user_id, ids)
    superseded: dict[str, tuple[str, ...]] = {}
    supersedes: dict[str, tuple[str, ...]] = {}
    if policy.lineage_window > 0:
        superseded = store.lineage_targets(user_id, ids, REL_SUPERSEDED_BY)
        supersedes = store.lineage_sources(user_id, ids, REL_SUPERSEDED_BY)
    if as_of and superseded:
        targets = tuple({target for group in superseded.values() for target in group})
        visible_targets = {r["id"] for r in store.rows_by_ids(user_id, targets, as_of)}
        superseded = {
            cid: tuple(t for t in group if t in visible_targets)
            for cid, group in superseded.items()
        }
    hits: list[SearchHit] = []
    chain = ""
    if policy.history_chain:
        chain = history_chain(store, user_id, substantive, query, policy.history_chain, as_of)
        if policy.history_chain >= 2:
            chain += root_cause_note(substantive, chain)
    char_budget, token_budget = policy.max_chars, policy.max_tokens

    def prefix(cid: str, item: Mapping[str, object], first: bool) -> str:
        diagnostic = bool(item.get("diagnostic_only"))
        source = _header(item)
        if not diagnostic:
            source = (chain if first else "") + source + (notes or {}).get(cid, "")
        if superseded.get(cid):
            source += "[superseded by " + " ".join(superseded[cid][:3]) + "]\n"
        if supersedes.get(cid):
            source += "[supersedes " + " ".join(supersedes[cid][:3]) + "]\n"
        chunk_anchors = () if diagnostic else anchors.get(cid, ())
        summary = anchor_summary(chunk_anchors)
        if summary:
            stale = stale_anchors(snapshot, chunk_anchors) if snapshot else ()
            marker = "[stale] " if stale else ""
            source += f"[anchors] {marker}{summary}\n"
        body = str(item["text"])
        if policy.skeleton_depth:
            skeleton = extract_skeleton(body, policy.skeleton_depth)
            if skeleton:
                source += f"[skeleton]\n{skeleton}\n"
        return source

    options = (
        resolve_lengths(ranked, choices, gate, store.db, user_id, query, known) if multi else {}
    )
    if policy.evidence_sets:
        receipt = pack_sets(ranked, original, proofs, query, policy, top_k, prefix, options)
        if receipts is not None:
            receipts.append(receipt)
        return list(receipt.hits)
    if options:
        ranked = _choose_lengths(ranked, {}, options, prefix)

    if policy.recheck and focus is None:
        ranked = relevant_rows(ranked, query)
        mark("filter", (r[0] for r in ranked))
    elif focus is not None:
        mark("filter", focus, "resolved")

    def deliver(cid: str, score: float, item: Mapping[str, object]) -> bool:
        nonlocal char_budget, token_budget
        if char_budget <= 0 or token_budget <= 0:
            return False
        diagnostic = bool(item.get("diagnostic_only"))
        source = prefix(cid, item, not hits)
        body = str(item["text"])
        content = source + body
        if core_only or policy.source_span or policy.recheck:
            full = SEPARATOR.join([*(h.content for h in hits), content])
            if len(full) > char_budget or estimate_tokens(full) > token_budget:
                return False
            hits.append(SearchHit(cid, content, score))
            return True
        size = estimate_tokens(content)
        if len(content) > char_budget or size > token_budget:
            important = [
                line
                for line in body.splitlines()
                if any(t in line.lower() for t in ("assert", "failed", "passed", "验证"))
            ]
            if query and important:
                focus = important[-1]
                pos = body.rfind(focus)
                if pos > 0:
                    body = body[pos:] + "\n[…]\n" + body[:pos]
            truncated = fit_text(source, body, char_budget, token_budget)
            if truncated is None and not hits and chain and not diagnostic:
                lines = chain.splitlines()
                compact = lines[1:5] if len(lines) >= 5 and lines[1].startswith("behavior=") else []
                if len(lines) > 1 and lines[1].startswith("behavior_conflict="):
                    compact = lines[1:2]
                if compact:
                    core = "\n".join(compact) + "\n"
                    cited = compact[0].partition(" @")[2].split()[0]
                    if (
                        cited in ranks
                        and len(core) <= char_budget
                        and estimate_tokens(core) <= token_budget
                    ):
                        if cid != cited:
                            return False
                        hits.append(SearchHit(cid, core, score))
                        char_budget -= len(core)
                        token_budget -= estimate_tokens(core)
                        return True
                source = source.removeprefix(chain)
                raw = source + body
                truncated = (
                    raw
                    if len(raw) <= char_budget and estimate_tokens(raw) <= token_budget
                    else fit_text(source, body, char_budget, token_budget)
                )
            if truncated is None:
                return False
            content, size = truncated, estimate_tokens(truncated)
        hits.append(SearchHit(cid, content, score))
        char_budget -= len(content)
        token_budget -= size
        return True

    slots = (
        evidence_slots(store, user_id, substantive, as_of)
        if policy.slot_packing and BUG.search(query)
        else None
    )
    ranked = reorder(user_id, query, ranked)
    selected = select_evidence(ranked, top_k, policy, deliver, slots=slots)
    mark("packing", (hit.id for hit in hits))
    if (core_only or focus) and selected:
        kept = {row[0]: row for row in selected}
        refs = _registered(store.db, user_id, list(kept), known, valid_at, query=query, claims=True)
        deps = tuple(_groups(refs, kept).items())
        if deps:
            check = Delivery(tuple(hits), (), (), (), (), char_budget, token_budget, deps)
            return list(check.revalidate(hits))
    return hits
