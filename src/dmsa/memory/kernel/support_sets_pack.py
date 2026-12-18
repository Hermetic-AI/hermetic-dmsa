"""将完整证明组按原句、格式和预算打包。"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from itertools import islice, product

from dmsa.memory.coding.budget import estimate_tokens
from dmsa.memory.coding.models import SearchHit, SearchPolicy
from dmsa.memory.coding.packing import select_evidence
from dmsa.memory.kernel.evidence_choice import legal_rows
from dmsa.memory.kernel.evidence_exact import Delivery as Delivery
from dmsa.memory.kernel.evidence_exact import optimize, ordered_ids
from dmsa.memory.kernel.evidence_groups import build_variants, prepare_context, relevant
from dmsa.memory.kernel.evidence_models import EvidenceBudget, EvidenceCandidate
from dmsa.memory.kernel.evidence_render import SEPARATOR
from dmsa.memory.kernel.evidence_text import answer_facets
from dmsa.memory.kernel.search_trace import mark
from dmsa.memory.kernel.span_types import SpanChoices
from dmsa.memory.kernel.support_spec_lexicon import query_specs
from dmsa.memory.kernel.verbatim_intent import clean_query
from dmsa.observability import observe_count

Ranked = tuple[str, float, Mapping[str, object]]
Proofs = dict[str, dict[str, list[tuple[tuple[str, str], ...]]]]
Render = Callable[[str, Mapping[str, object], bool], str]


def _groups(proofs: Proofs, rows: Mapping[str, Ranked]) -> dict[str, tuple[str, ...]]:
    """把仍在可见区间里的逐行证明合成整片的备选证明。"""
    lines = {
        cid: {line.strip() for line in str(row["text"]).splitlines()}
        for cid, _, row in rows.values()
        if not row.get("diagnostic_only")
    }
    groups: dict[str, tuple[str, ...]] = {}
    for head, claims in proofs.items():
        if head not in lines:
            continue
        demands = [
            [
                group
                for group in options
                if all(m in lines and (not body or body in lines[m]) for m, body in group)
            ]
            for line, options in claims.items()
            if not line or line in lines[head]
        ]
        if not demands:
            continue
        if not all(demands):
            groups[head] = (head, "")
            continue
        for n, combo in enumerate(islice(product(*demands), 128)):
            groups[f"{head}#{n}"] = tuple(dict.fromkeys([head, *(m for g in combo for m, _ in g)]))
    return groups


def _choose_lengths(
    ranked: Sequence[Ranked], proofs: Proofs, choices: Mapping[str, SpanChoices], render: Render
) -> list[Ranked]:
    """保留原句和限定等价的最短档。对来源头、锚点和说明重新计费。"""
    required = {head: set(lines) - {""} for head, lines in proofs.items()}
    for lines in proofs.values():
        for options in lines.values():
            for group in options:
                for member, body in group:
                    if body:
                        required.setdefault(member, set()).add(body)
    result = []
    for cid, score, row in ranked:
        options_for_row = legal_rows(row, choices.get(cid), required.get(cid, set()))
        if options_for_row:
            best = min(
                options_for_row, key=lambda r: len(render(cid, r, False)) + len(str(r["text"]))
            )
            result.append((cid, score, best))
    mark("span", (r[0] for r in result))
    return result


def pack_sets(
    ranked: Sequence[Ranked],
    original: set[str],
    proofs: Proofs,
    query: str,
    policy: SearchPolicy,
    top_k: int,
    render: Render,
    choices: Mapping[str, SpanChoices] | None = None,
) -> Delivery:
    """用实际来源头和正文给整组计费。补齐空位也要满足依赖，最后重新核对。"""
    budget = EvidenceBudget(policy.max_chars, policy.max_tokens, min(top_k, policy.evidence_limit))
    if choices:
        ranked = _choose_lengths(ranked, proofs, choices, render)
    rows = {r[0]: r for r in ranked if str(r[2]["text"]).strip()}
    ranked = list(rows.values())
    groups = _groups(proofs, rows)
    business = clean_query(query)
    specs = query_specs(business)
    candidates = []
    eligible = set()
    heads = {g[0] for g in groups.values()}
    for cid, score, row in ranked:
        body = str(row["text"])
        facets = answer_facets(body, specs, business) if cid in original else frozenset()
        if row.get("resolved_focus"):
            mark("filter", [cid], "resolved")
        if row.get("resolved_focus") or relevant(row, query, facets, specs, cid):
            eligible.add(cid)
        if cid in heads and cid in original and facets:
            facets |= {"proof:" + cid}
        candidates.append(EvidenceCandidate(cid, body, score=score, facets=facets))
    mark("filter", eligible)
    ctx = prepare_context(candidates, registered_groups=groups, max_candidates=len(rows))
    variants = tuple(
        v
        for v in build_variants(ctx, budget)
        if v.complete and v.root in original and eligible.intersection(v.members)
    )
    mark("groups", (m for v in variants for m in v.members))
    eligible = {v.root for v in variants}
    ctx.weights.update(
        {f: 0.25 for f in ctx.required_facets if f == "status" or f.startswith("topic:")}
    )
    blocks = {
        (cid, first): render(cid, row, first) + str(row["text"])
        for cid, _, row in ranked
        for first in (True, False)
    }

    def cost(ids: tuple[str, ...]) -> tuple[int, int, int] | None:
        if len(ids) > budget.max_items:
            return None
        if len(select_evidence([rows[m] for m in ids], top_k, policy)) != len(ids):
            return None
        text = SEPARATOR.join(blocks[m, i == 0] for i, m in enumerate(ids))
        chars, tokens = len(text), estimate_tokens(text)
        if chars > budget.char_budget or tokens > budget.token_budget:
            return None
        return chars, tokens, len(ids)

    chosen = optimize(ctx, variants, budget, cost)
    selected = ordered_ids(chosen, ctx)
    ids = selected
    # 完全装得下时维持原相关度顺序。只补入整套证明使用到的新增前提。
    for cid, _, _ in ranked:
        if len(ids) >= budget.max_items:
            break
        if cid not in eligible or cid in ids:
            continue
        options = [v for v in variants if v.root == cid]
        trials = [tuple(dict.fromkeys((*ids, *v.members))) for v in options]
        feasible = [(price, trial) for trial in trials if (price := cost(trial)) is not None]
        if feasible:
            ids = min(feasible)[1]
    if original.intersection(rows).issubset(ids) or len(ids) > len(selected):
        ordered = tuple(m for m in rows if m in ids)
        if cost(ordered) is not None:
            ids = ordered
    mark("packing", ids)
    mark("capacity", ids, f"{budget.max_items}/{budget.char_budget}/{budget.token_budget}")
    hits = tuple(SearchHit(m, blocks[m, i == 0], rows[m][1]) for i, m in enumerate(ids))
    planned = tuple(key for key, g in groups.items() if set(ids).issuperset(g))
    actual = {
        h.id
        for i, h in enumerate(hits)
        if h.content == render(h.id, rows[h.id][2], i == 0) + str(rows[h.id][2]["text"])
    }
    visible = tuple(key for key, g in groups.items() if actual.issuperset(g))
    missing = tuple(sorted(heads - {groups[key][0] for key in visible}))
    final = SEPARATOR.join(h.content for h in hits)
    chars, tokens = len(final), estimate_tokens(final)
    observe_count("dmsa.sets.selected", len(selected))
    observe_count("dmsa.sets.visible", len(visible))
    if (
        actual.intersection(missing)
        or actual != set(ids)
        or cost(ids) != (chars, tokens, len(hits))
    ):
        return Delivery((), selected, planned, (), tuple(sorted(heads)), 0, 0)
    bundles = tuple(
        (v.root, *(m for m in v.members if m != v.root))
        for v in variants
        if actual.issuperset(v.members)
    )
    return Delivery(
        hits, selected, planned, visible, missing, chars, tokens, tuple(groups.items()), bundles
    )
