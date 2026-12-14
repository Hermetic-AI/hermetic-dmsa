"""在冻结的读写快照上只读复现判别器与条件观测的每一道门, 记录首个卡点。

本模块不改任何状态: 复现过程只读库, 不写 ranks, 之后仍然调用原始实现并核对
产出条数, 以证明复现与真实执行一致。
"""

from __future__ import annotations

import json
import sqlite3
import sys
from collections import Counter
from contextlib import ExitStack
from pathlib import Path
from typing import Any
from unittest.mock import patch

SAMPLE_LIMIT = 6
SAMPLE_WIDTH = 160


def _sample(lines: list[str]) -> list[str]:
    """保留少量原始行作为证据, 避免结果文件被正文淹没。"""
    return [line[:SAMPLE_WIDTH] for line in lines[:SAMPLE_LIMIT]]


def trace_selector(
    store: Any, scope: str, query: str, ranks: dict[str, float], policy: Any, as_of: Any
) -> dict[str, Any]:
    """逐门复现 selector.discriminate, 返回每一门的真实计数与首个卡点。"""
    from dmsa.memory.coding.extraction import line_verdict
    from dmsa.memory.coding.temporal import as_of_filter
    from dmsa.memory.coding.trust_store import evicted_ids
    from dmsa.memory.kernel import selector

    info: dict[str, Any] = {
        "guard_ranks": bool(ranks),
        "guard_weight": bool(policy.diagnostic_weight),
        "guard_bug": bool(selector.BUG.search(query)),
    }
    if not (ranks and policy.diagnostic_weight and selector.BUG.search(query)):
        info["first_failed_gate"] = "guard"
        return info
    seeds = sorted(ranks, key=lambda k: (-ranks[k], k))[:12]
    slots = ",".join("?" for _ in seeds)
    clause, params = as_of_filter("c", as_of)
    graph = store.db.execute(
        "SELECT DISTINCT b.chunk_id FROM code_relations a JOIN code_relations b "
        "ON b.user_id=a.user_id AND b.target=a.target JOIN chunks c ON c.id=b.chunk_id "
        f"WHERE a.user_id=? AND a.chunk_id IN ({slots}) AND a.rel_type IN "
        "('calls_at','frame_at','defines_at') "
        "AND b.rel_type IN ('calls_at','frame_at','defines_at') "
        "AND (a.rel_type='defines_at')<>(b.rel_type='defines_at') "
        + clause
        + " ORDER BY b.chunk_id LIMIT 12",
        (scope, *seeds, *params),
    ).fetchall()
    cards = store.db.execute(
        f"SELECT DISTINCT card FROM evidence_fields WHERE user_id=? "
        f"AND (chunk IN ({slots}) OR card IN ({slots})) ORDER BY card LIMIT 12",
        (scope, *seeds, *seeds),
    ).fetchall()
    ids = tuple(r[0] for r in cards)
    info.update(n_seeds=len(seeds), n_graph=len(graph), n_cards=len(ids))
    info["scope_evidence_rows"] = store.db.execute(
        "SELECT COUNT(*) FROM evidence_fields WHERE user_id=?", (scope,)
    ).fetchone()[0]
    info["scope_distinct_cards"] = store.db.execute(
        "SELECT COUNT(DISTINCT card) FROM evidence_fields WHERE user_id=?", (scope,)
    ).fetchone()[0]
    info["seed_roles"] = dict(
        Counter(str(r["role"]) for r in store.rows_by_ids(scope, tuple(seeds), as_of))
    )
    if not ids:
        info["first_failed_gate"] = "no_cards"
        return info
    card_rows = list(store.rows_by_ids(scope, ids, as_of))
    info["n_card_rows"] = len(card_rows)
    info["card_outcomes"] = dict(Counter(str(r["outcome"]) for r in card_rows))
    visible = {str(r["id"]): r for r in card_rows if r["outcome"] == "reported_success"}
    info["n_visible"] = len(visible)
    if len(visible) < 2:
        info["first_failed_gate"] = "visible_lt_2"
        return info
    slots = ",".join("?" for _ in visible)
    entries = list(
        store.db.execute(
            "SELECT card,field,chunk,start,end FROM evidence_fields WHERE user_id=? "
            f"AND card IN ({slots}) AND field IN ('patch','validation','before_test') "
            "ORDER BY card,field,chunk,start LIMIT 48",
            (scope, *visible),
        )
    )
    info["n_entries"] = len(entries)
    info["entry_fields"] = dict(Counter(str(r["field"]) for r in entries))
    if not entries:
        info["first_failed_gate"] = "no_evidence_entries"
        return info
    source_ids = tuple(dict.fromkeys(r["chunk"] for r in entries))[:24]
    rows = {r["id"]: r for r in store.rows_by_ids(scope, source_ids, as_of)}
    evicted = evicted_ids(store.db, scope, (*visible, *rows))
    info["n_source_chunks"] = len(source_ids)
    info["n_source_rows"] = len(rows)
    info["n_evicted"] = len(evicted)
    patches: dict[str, tuple[str, str]] = {}
    patch_ids: dict[str, str] = {}
    observations: dict[tuple[str, str], list[tuple[str, str, str]]] = {}
    scanned = 0
    matched = 0
    shape: Counter[str] = Counter()
    unmatched: list[str] = []
    for entry in entries:
        cid, card = entry["chunk"], entry["card"]
        if cid not in rows or cid in evicted or card in evicted:
            continue
        row = rows[cid]
        body = row["text"][entry["start"] - row["start"] : entry["end"] - row["start"]]
        if entry["field"] == "patch":
            patch_ids[card] = cid
            patches[card] = (str(visible[card]["paths"]).split()[0], body.strip())
            continue
        for line in body.splitlines():
            scanned += 1
            checks = selector.CHECK.findall(line)
            state = line_verdict(line)
            shape[f"checks={len(checks)},state={state or 'none'}"] += 1
            if len(checks) == 1 and state:
                matched += 1
                observations.setdefault((checks[0], entry["field"]), []).append(
                    (card, state, cid)
                )
            elif len(unmatched) < SAMPLE_LIMIT:
                unmatched.append(line)
    info.update(
        n_lines_scanned=scanned,
        n_lines_matched=matched,
        line_shape=dict(shape),
        unmatched_samples=_sample(unmatched),
        n_cards_with_patch=len(patches),
        cards_without_patch=sorted(set(visible) - set(patches)),
        n_distinct_patches=len(set(patches.values())),
        n_observation_keys=len(observations),
    )
    if len(patches) < 2:
        info["first_failed_gate"] = "fewer_than_2_cards_with_patch"
        return info
    if len(set(patches.values())) < 2:
        info["first_failed_gate"] = "patches_not_distinct"
        return info
    if not observations:
        info["first_failed_gate"] = "no_check_verdict_line"
        return info
    accepted = 0
    rejected_verdicts = 0
    rejected_pair = 0
    groups_out: list[dict[str, Any]] = []
    for (test, phase), group in observations.items():
        verdicts: dict[tuple[str, str], set[str]] = {}
        for card, state, _ in group:
            if card in patches:
                verdicts.setdefault(patches[card], set()).add(state)
        groups_out.append(
            {
                "check": test,
                "phase": phase,
                "n_members": len(group),
                "n_distinct_cards": len({card for card, _s, _c in group}),
                "n_distinct_patches": len({patches[c] for c, _s, _p in group if c in patches}),
                "states": sorted({state for _c, state, _p in group}),
                "members": [
                    {
                        "card": card[:12],
                        "state": state,
                        "patch_chunk": patch_ids.get(card, "")[:12],
                    }
                    for card, state, _cid in group
                ],
            }
        )
        for card, state, _cid in group:
            if card not in patches or len(verdicts[patches[card]]) != 1:
                rejected_verdicts += 1
                continue
            hit = False
            for other, opposite, _rival in group:
                if (
                    other in patches
                    and patches[other] != patches[card]
                    and opposite != state
                    and len(verdicts[patches[other]]) == 1
                ):
                    hit = True
                    break
            if hit:
                accepted += 1
            else:
                rejected_pair += 1
    info.update(
        n_accepted_pairs=accepted,
        n_rejected_by_verdict_uniqueness=rejected_verdicts,
        n_rejected_by_no_opposite_pair=rejected_pair,
        n_groups_single_card=sum(1 for g in groups_out if g["n_distinct_cards"] == 1),
        n_groups_multi_card=sum(1 for g in groups_out if g["n_distinct_cards"] > 1),
        groups=groups_out,
    )
    info["first_failed_gate"] = "none" if accepted else "no_accepted_pair"
    return info


def worker() -> None:
    """用给定快照的 dmsa 打开库, 记录判别器与条件观测的真实门计数。"""
    from dmsa.memory import CodingMemory, SearchPolicy
    from dmsa.memory.coding import retrieval

    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from benchmarks.coding.diagnostic_conditions import trace_conditions

    payload = json.load(sys.stdin)
    with sqlite3.connect(payload["db"]) as conn:
        conn.execute("INSERT OR IGNORE INTO metadata VALUES('field_provenance_v3','1')")
    memory = CodingMemory(payload["db"], policy=SearchPolicy(**payload.get("policy", {})))
    trace: dict[str, Any] = {"selector": None, "conditions": None}
    original = retrieval.discriminate
    original_conditions = getattr(retrieval, "condition_notes", None)

    def traced(store, scope, query, ranks, policy, as_of):
        info = trace_selector(store, scope, query, ranks, policy, as_of)
        notes = original(store, scope, query, ranks, policy, as_of)
        info["notes_from_original"] = len(notes)
        trace["selector"] = info
        return notes

    def conditioned(store, scope, ranks, as_of, weight):
        info = trace_conditions(store, scope, ranks, as_of)
        info["called"] = True
        info["weight"] = weight
        notes = original_conditions(store, scope, ranks, as_of, weight)
        info["notes_from_original"] = len(notes)
        trace["conditions"] = info
        return notes

    try:
        with ExitStack() as stack:
            stack.enter_context(patch.object(retrieval, "discriminate", traced))
            if original_conditions:
                stack.enter_context(patch.object(retrieval, "condition_notes", conditioned))
            hits = memory.search(payload["query"], "trial", 100)
        trace["n_hits"] = len(hits)
        trace["hit_ids"] = [h.id for h in hits]
    finally:
        memory.close()
    print(json.dumps(trace, ensure_ascii=False))


if __name__ == "__main__":
    worker()
