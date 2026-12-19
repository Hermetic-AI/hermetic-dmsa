"""按策略开关分派的读取闸门, 以及只按方向 01 的可见性核对的两条路径.

- :func:`policy_gate`: 通用检索的候选阶段与装包前共用。证据状态开关打开走统一判定
  (:func:`dmsa.memory.kernel.support_gate.gate_chunks`), 条件化更新开关也打开时再叠上
  01 的可见断言; 只打开条件化更新开关时只按 01 的可见性核对; 两个都关时不核对。
- :func:`scope_gate` / :func:`visible_fact_hits`: 「只按 01 的可见性核对」本身 —— 切片
  与事实视图各一条, 都不套用 05 的规则 (同键取代、依赖组、主体状态)。
- :func:`claim_candidates` / :func:`current_fact_hits`: 事实视图的候选补入与带闸门的整个
  事实视图。事实视图自己的候选生成 (``fact_hits``) 对每个 (主语, 关系) 只取生效日与
  版本最新的一档, 不认识条件; 带条件的另一条 (工作日 / 周末各一条) 在进入核对之前就被
  排除。按同一批 (主语, 关系) 向 01 要出该坐标下可见的断言, 把漏掉的补在后面。

两个开关由此各自独立: 关掉 01, 05 不读 01 的任何表; 关掉 05, 01 的可见性照样生效。
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from dmsa.memory.adapters.text import fact_hits
from dmsa.memory.coding.models import SearchHit, SearchPolicy
from dmsa.memory.kernel.support_claims import claims_in, layout_of
from dmsa.memory.kernel.support_eval import SupportState
from dmsa.memory.kernel.support_gate import (
    GateResult,
    gate_chunks,
    gate_fact_hits,
    line_delivery,
    segments,
)
from dmsa.memory.kernel.support_locate import locate_rewrites
from dmsa.memory.kernel.support_nodes import claim_key
from dmsa.memory.kernel.support_revision import (
    claim_rules,
    query_context,
    visible_claims_for,
)
from dmsa.memory.kernel.support_state import SupportContext, SupportVerdict
from dmsa.observability import observe_count

# 事实视图补位的上限: 一次核对剔除了几条, 就多问几条, 但不超过这个数。
FACT_BACKFILL = 4
MAX_FACT_HITS = 50
# 一次最多补入多少条 01 的可见断言 (与 fact_hits 每个键最多 8 条同一量级)。
MAX_ADMITTED = 8


def _fact_keys(
    db: sqlite3.Connection, scope: str, nodes: set[tuple[str, str]]
) -> set[tuple[str, str]]:
    """返回这些事实行所属的 (主语, 关系) 键."""
    keys: set[tuple[str, str]] = set()
    listed = sorted(nodes)
    for index in range(0, len(listed), 200):
        window = listed[index : index + 200]
        values = ",".join("(?,?)" for _ in window)
        rows = db.execute(
            "SELECT DISTINCT subject,relation FROM temporal_facts WHERE user_id=? "
            f"AND (mid,body) IN (VALUES {values})",
            (scope, *(part for node in window for part in node)),
        ).fetchall()
        keys.update((str(row[0]), str(row[1])) for row in rows)
    return keys


def claim_candidates(
    db: sqlite3.Connection,
    scope: str,
    hits: Sequence[SearchHit],
    *,
    valid_at: str | None = None,
    known_rev: int | None = None,
    query: str = "",
) -> list[SearchHit]:
    """把事实视图的候选生成漏掉的、01 判为可见的断言补回来 (条件化更新开关打开时使用).

    只看 ``hits`` 里已出现的那些 (主语, 关系): 同键下 01 判为可见、又不在这批返回里的
    断言, 按 ``[source=消息] 正文`` 的格式补在后面, 再由调用方过闸门。没有断言可依时
    返回空列表。
    """
    present = {(mid, body) for _, parts in segments(hits) for mid, body, _ in parts}
    if not present:
        return []
    keys = _fact_keys(db, scope, present)
    if not keys:
        return []
    context = SupportContext(scope, valid_at, known_rev)
    guard = query_context(query)
    rules = claim_rules(db, scope, context.day, context.rev, guard)
    shown = {claim_key(mid, body) for mid, body in present}
    added: list[SearchHit] = []
    for claim in visible_claims_for(db, scope, context.day, context.rev, guard):
        if (claim.subject, claim.relation) not in keys or claim_key(claim.mid, claim.body) in shown:
            continue
        if rules.hidden_of(claim.mid, claim.body) is not None:
            continue
        shown.add(claim_key(claim.mid, claim.body))
        added.append(SearchHit(claim.mid, f"[source={claim.mid}] {claim.body}", 1.0))
        if len(added) >= MAX_ADMITTED:
            break
    observe_count("dmsa.support.claims_admitted", len(added))
    return added


def visible_fact_hits(
    db: sqlite3.Connection,
    scope: str,
    hits: Sequence[SearchHit],
    *,
    valid_at: str | None = None,
    known_rev: int | None = None,
    query: str = "",
) -> list[SearchHit]:
    """事实视图只按 01 的可见性核对 (条件化更新开关单独打开时使用).

    先把候选生成漏掉的可见断言补进来, 再剔除被取代、被撤回、落入例外窗口或与查询语境
    冲突的断言所在的返回; 其余照原样返回。
    """
    listed = [
        *hits,
        *claim_candidates(db, scope, hits, valid_at=valid_at, known_rev=known_rev, query=query),
    ]
    parsed = segments(listed)
    context = SupportContext(scope, valid_at, known_rev)
    rules = claim_rules(db, scope, context.day, context.rev, query_context(query))
    kept = [
        hit
        for hit, parts in parsed
        if all(rules.hidden_of(mid, body) is None for mid, body, _ in parts)
    ]
    observe_count("dmsa.support.gate_checked", sum(len(parts) for _, parts in parsed))
    observe_count("dmsa.support.gate_dropped", len(parsed) - len(kept))
    return kept


def scope_gate(
    db: sqlite3.Connection,
    scope: str,
    chunk_ids: Iterable[str],
    *,
    valid_at: str | None = None,
    known_rev: int | None = None,
    query: str = "",
) -> GateResult:
    """切片只按 01 的可见性核对 (条件化更新开关单独打开时使用).

    只看 01 登记过断言的行: 每一行都不作现状的切片整条让位; 一部分不作现状的收窄为
    现行行或就地留说明; 带例外残余的现行断言加说明。没有登记过的行照常交付。
    """
    ids = tuple(dict.fromkeys(chunk_ids))
    if not ids:
        return GateResult()
    layout = layout_of(db, scope, ids)
    if not layout:
        return GateResult()
    context = SupportContext(scope, valid_at, known_rev)
    rules = claim_rules(db, scope, context.day, context.rev, query_context(query))
    if not rules.known:
        return GateResult()
    found, nodes = claims_in(db, scope, layout, ids, claims=True)
    withdrawn = SupportState.WITHDRAWN
    verdicts: dict[str, SupportVerdict] = {}
    examined = 0
    for (item, text), node in nodes.items():
        mid = layout[item].message_id
        if not rules.knows(mid, text):
            continue
        examined += 1
        hidden = rules.hidden_of(mid, text)
        if hidden is not None:
            verdicts[node] = SupportVerdict(node, withdrawn, True, hidden[0], successors=hidden[1])
        elif rules.is_restricted(mid, text):
            verdicts[node] = SupportVerdict(node, SupportState.SUPPORTED, True, "restricted")
    dropped, rewrites, notes = line_delivery(db, scope, found, nodes, verdicts)
    result = GateResult(frozenset(dropped), rewrites, notes, examined)
    observe_count("dmsa.support.gate_checked", result.checked)
    observe_count("dmsa.support.gate_dropped", len(result.dropped))
    return result


def current_fact_hits(
    db: sqlite3.Connection,
    scope: str,
    query: str,
    k: int,
    day: str,
    revision: int | None,
    *,
    claims: bool = False,
) -> list[SearchHit] | None:
    """证据状态开关打开时的事实视图: 剔除非现行断言后做一次有界补位.

    事实索引本身已按版本剔除撤销与失效的派生事实; 这里再补上统一判定多出来的部分
    登记了依赖却凑不齐完整依据的结论, 并给并列矛盾的断言加标注。没有识别出主语时返回
    None 交给通用检索; 识别出了但剔空则返回空列表 —— 旧值不能换一条路径重新出现。
    ``claims`` 为真时先把 01 判为可见的断言补进候选, 再叠上 01 的可见性核对。
    """

    def check(limit: int) -> tuple[list[SearchHit], int]:
        listed = fact_hits(db, scope, query, limit, day, revision) or []
        if claims:
            listed = [
                *listed,
                *claim_candidates(db, scope, listed, valid_at=day, known_rev=revision, query=query),
            ]
        return gate_fact_hits(
            db, scope, listed, valid_at=day, known_rev=revision, claims=claims, query=query
        )

    if fact_hits(db, scope, query, k, day, revision) is None:
        return None
    kept, dropped = check(k)
    if dropped and len(kept) < k:
        kept, _dropped = check(min(MAX_FACT_HITS, k + FACT_BACKFILL * dropped))
    return kept[:k]


def policy_gate(
    db: sqlite3.Connection,
    scope: str,
    chunk_ids: Iterable[str],
    *,
    policy: SearchPolicy,
    query: str = "",
    valid_at: str | None = None,
    known_rev: int | None = None,
) -> GateResult:
    """按策略开关核对一批切片 (通用检索的候选阶段与装包前共用)."""
    from dmsa.memory.kernel.search_trace import mark

    if policy.support_state or policy.scope_revision:
        chunk_ids = tuple(chunk_ids)
        if policy.support_state:
            mark("support_state", chunk_ids)
        if policy.scope_revision:
            mark("scope_revision", chunk_ids)
    if policy.support_state:
        return gate_chunks(
            db,
            scope,
            chunk_ids,
            valid_at=valid_at,
            known_rev=known_rev,
            claims=policy.scope_revision > 0,
            query=query,
        )
    if policy.scope_revision:
        return scope_gate(db, scope, chunk_ids, valid_at=valid_at, known_rev=known_rev, query=query)
    return GateResult()


def _shrink(
    by_id: dict[str, dict[str, Any]], rewrites: Mapping[str, tuple[int, int, str]]
) -> frozenset[str]:
    """把一批收窄 (相对各片正文的 起始, 结束, 新正文) 落到装包用的行上, 返回实际改写的证据."""
    shrunk: set[str] = set()
    for cid, (start, end, text) in rewrites.items():
        if cid in by_id:
            base = int(by_id[cid]["start"])
            by_id[cid].update(start=base + start, end=base + end, text=text)
            shrunk.add(cid)
    return frozenset(shrunk)


def prepare_rows(
    db: sqlite3.Connection,
    scope: str,
    rows: Sequence[sqlite3.Row],
    gate: GateResult | None,
    *,
    policy: SearchPolicy,
    query: str,
    known_rev: int | None,
) -> dict[str, dict[str, Any]]:
    """装包用的行: 把有效性闸门与原文定位 (04) 的收窄落到行上.

    收窄后的证据同步改写来源头区间与正文, 两者仍然指向同一段原文。闸门已经收窄过的
    证据不再定位。
    """
    by_id: dict[str, dict[str, Any]] = {str(row["id"]): dict(row) for row in rows}
    trimmed = _shrink(by_id, gate.rewrites if gate else {})
    if policy.source_span:
        located = locate_rewrites(db, scope, by_id, query, known_rev=known_rev, skip=trimmed)
        _shrink(by_id, located)
    return by_id


__all__ = [
    "claim_candidates",
    "current_fact_hits",
    "policy_gate",
    "prepare_rows",
    "scope_gate",
    "visible_fact_hits",
]
