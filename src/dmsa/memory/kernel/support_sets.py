"""03 装包接线。先收集已登记依据，再让首轮、补查与前提一起过闸和装包。"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Mapping, Sequence

from dmsa.memory.kernel.evidence_choice import length_choices
from dmsa.memory.kernel.evidence_exact import Delivery as Delivery
from dmsa.memory.kernel.evidence_groups import relevant
from dmsa.memory.kernel.evidence_text import answer_facets
from dmsa.memory.kernel.span_types import SpanChoices
from dmsa.memory.kernel.support_claims import claims_in, layout_of
from dmsa.memory.kernel.support_gate import GateResult
from dmsa.memory.kernel.support_groups import visible_groups
from dmsa.memory.kernel.support_nodes import Node, as_node
from dmsa.memory.kernel.support_sets_pack import _choose_lengths, _groups, pack_sets
from dmsa.memory.kernel.support_spec_lexicon import query_specs
from dmsa.memory.kernel.support_state import SupportContext, resolve_support
from dmsa.memory.kernel.verbatim_intent import clean_query

Options = Mapping[str, SpanChoices]
Resolver = Callable[[Mapping[str, Mapping[str, object]], GateResult | None], Options]

Ranked = tuple[str, float, Mapping[str, object]]
# 每个可见结论行必须至少有一个完整组，成员绑定 (切片，原句)。
Proofs = dict[str, dict[str, list[tuple[tuple[str, str], ...]]]]
Render = Callable[[str, Mapping[str, object], bool], str]

__all__ = [
    "Delivery",
    "Options",
    "Proofs",
    "Ranked",
    "Render",
    "Resolver",
    "_choose_lengths",
    "_groups",
    "_registered",
    "extra_ids",
    "pack_sets",
    "relevant_rows",
    "resolve_lengths",
]


def _carrier(db: sqlite3.Connection, scope: str, member: str) -> tuple[str, str]:
    """不可定位或跨域时保留缺口，禁止过滤掉缺失成员后把剩余成员当整组。"""
    node = as_node(member)
    if node.scope != scope:
        return "", ""
    if node.kind == "chunk":
        return node.key, ""
    if not node.body:
        return "", ""
    rows = db.execute(
        "SELECT id,text FROM chunks WHERE user_id=? AND message_id=? "
        "AND instr(text,?)>0 ORDER BY start,id",
        (scope, node.key, node.body),
    )
    for cid, text in rows:
        if node.body in {line.strip() for line in text.splitlines()}:
            return str(cid), node.body
    return "", node.body


def _registered(
    db: sqlite3.Connection,
    scope: str,
    ids: Sequence[str],
    known_rev: int | None,
    valid_at: str | None = None,
    *,
    query: str = "",
    claims: bool = False,
) -> Proofs:
    """按同一时点解析多层依赖；登记存在但无可用组时保留空选项。"""
    context = SupportContext(scope, valid_at, known_rev, claims, query)
    result: Proofs = {}
    pending = set(ids)
    seen: set[str] = set()
    for _ in range(4):
        batch = sorted(pending - seen)
        if not batch:
            break
        seen.update(batch)
        layout = layout_of(db, scope, batch)
        _, nodes = claims_in(db, scope, layout, sorted(layout), claims=claims)
        nodes.update({(cid, ""): Node.chunk(scope, cid).id for cid in layout})
        registered = visible_groups(db, scope, sorted(set(nodes.values())), context.rev)
        verdicts = resolve_support(db, context, registered)
        for (cid, line), node in nodes.items():
            if node not in verdicts:
                continue
            options = result.setdefault(cid, {}).setdefault(line, [])
            verdict = verdicts[node]
            if not verdict.current:
                continue
            for group in verdict.groups:
                if not group:
                    continue
                members = tuple(_carrier(db, scope, m) for m in group)
                options.append(members)
                pending.update(m for m, _ in members if m)
    for cid in pending - seen:
        result[cid] = {"": []}
    return result


def extra_ids(proofs: Proofs, original: set[str]) -> list[str]:
    """只扩展域内已定位的来源。"""
    return sorted(
        {
            m
            for claims in proofs.values()
            for options in claims.values()
            for group in options
            for m, _ in group
            if m
        }
        - original
    )


def resolve_lengths(
    ranked: Sequence[Ranked],
    choices: Options | Resolver | None,
    gate: GateResult | None,
    db: sqlite3.Connection,
    scope: str,
    query: str,
    known: int | None,
) -> Options:
    """只对获准行取档。已改写行不能恢复片外原句，明确拒绝时不能恢复任何正文。"""
    pool = {m: r for m, _, r in ranked}
    if choices is None:
        return length_choices(db, scope, pool, query, known)
    supplied = choices(pool, gate) if callable(choices) else choices
    return {
        m: supplied[m]
        for m in pool
        if m in supplied and not (gate and m in gate.rewrites and supplied[m].long)
    }


def relevant_rows(ranked: list[Ranked], query: str) -> list[Ranked]:
    """按与组合路径相同的要求检查单开复查的候选。"""
    business = clean_query(query)
    specs = query_specs(business)
    return [
        r
        for r in ranked
        if relevant(r[2], query, answer_facets(str(r[2]["text"]), specs, business), specs, r[0])
    ]
