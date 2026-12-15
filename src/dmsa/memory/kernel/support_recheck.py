"""接入方向 02 的库内证据复查: 候选阶段的一次有界补查 (``SearchPolicy.recheck`` 打开时使用).

02 负责触发判断、一次只读取证与合并 (:mod:`recheck` / :mod:`recheck_merge`); 本模块只做
接线, 不重复它的算法:

1. 把闸门之后的首轮候选装配成 :class:`RecheckCandidate`: 写入版本、条款键, 以及 05 的
   状态标志 —— 闸门判为争议的候选 ``disputed``; 切片里有已不是现状的行 (被收窄或就地
   留了说明) 的候选 ``superseded``, 让 02 去找回那一行的更正;
2. 调一次 :func:`recheck_candidates` (预算 1 次, 由 02 判定是否值得);
3. 消费合并结果: 被明确更正的首轮候选让位; 补查来的证据**再过一遍闸门** (与首轮同一套
   有效性规则) 后才进入装包 —— 切片证据并入候选名次 (更正排最前, 其余接在首轮之后),
   事实层证据在装包后插入; 首轮里「较新值排在较旧值之后」的排序缺口直接调换。

02 判定停止 (证据健康 / 额度用尽 / 没有检索键) 时候选原样返回。开关关闭时调用方不会
走到这里。
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

from dmsa.memory.coding.models import SearchHit, SearchPolicy
from dmsa.memory.coding.ranking import QueryFeatures
from dmsa.memory.coding.recheck_lookup import SqliteRecheckLookup
from dmsa.memory.coding.storage import CodingStore
from dmsa.memory.kernel.recheck_merge import RecheckReport, recheck_candidates
from dmsa.memory.kernel.recheck_signals import (
    conflict_pairs,
    ordered_by_revision,
    ordering_inverted,
)
from dmsa.memory.kernel.recheck_types import RecheckBudget, RecheckCandidate
from dmsa.memory.kernel.support_gate import DISPUTED, GateResult, gate_fact_hits
from dmsa.memory.kernel.support_nodes import claim_key, slots
from dmsa.memory.kernel.support_policy_gate import policy_gate, visible_fact_hits
from dmsa.observability import observe_count

# 候选按名次取前多少条参与补查 (与 02 的候选额度同一量级)。
MAX_CANDIDATES = 8
# 名次微调的步长: 只用来表达先后, 不改变首轮候选之间的相对顺序。
STEP = 1e-3
CORRECTION = "correction"


@dataclass(frozen=True)
class CandidateSet:
    """候选阶段的产出: 名次表、查询特征, 以及装包后插入的事实层补查证据 (按角色排序)."""

    ranks: dict[str, float]
    features: QueryFeatures
    extra_hits: tuple[tuple[str, SearchHit], ...] = ()
    report: RecheckReport | None = None


def _candidates(
    db: sqlite3.Connection,
    scope: str,
    ordered: Sequence[str],
    ranks: Mapping[str, float],
    gate: GateResult,
) -> tuple[tuple[RecheckCandidate, ...], dict[str, str]]:
    """把首轮候选装配成复查候选: 正文与写入版本取自切片, 条款键取自切片所在消息的事实.

    一条切片所在的消息里只涉及一个 (主语, 关系) 键时才给出条款键, 否则留给 02 按句内
    片段判定。返回 (复查候选, 切片 ID → 正文)。
    """
    rows = db.execute(
        "SELECT c.id,c.text,r.revision FROM chunks c JOIN requests r ON r.user_id=c.user_id "
        f"AND r.request_id=c.request_id WHERE c.user_id=? AND c.id IN ({slots(ordered)})",
        (scope, *ordered),
    ).fetchall()
    texts = {str(row["id"]): str(row["text"]) for row in rows}
    revisions = {str(row["id"]): int(row["revision"]) for row in rows}
    clauses: dict[str, set[str]] = {}
    for row in db.execute(
        "SELECT DISTINCT c.id,f.subject,f.relation FROM chunks c JOIN temporal_facts f "
        f"ON f.user_id=c.user_id AND f.mid=c.message_id WHERE c.user_id=? "
        f"AND c.id IN ({slots(ordered)})",
        (scope, *ordered),
    ).fetchall():
        clauses.setdefault(str(row["id"]), set()).add(f"{row['subject']}|{row['relation']}")
    found = []
    for item in ordered:
        keys = clauses.get(item, set())
        found.append(
            RecheckCandidate(
                source_id=item,
                text=texts[item],
                score=ranks[item],
                revision=revisions[item],
                clause=next(iter(keys)) if len(keys) == 1 else "",
                superseded=item in gate.rewrites,
                disputed=DISPUTED in gate.notes.get(item, ""),
            )
        )
    return tuple(found), texts


def _chunk_ids(db: sqlite3.Connection, scope: str, ids: Sequence[str]) -> set[str]:
    """返回这些来源 ID 里属于本作用域切片的那部分 (其余是事实表的消息 ID)."""
    if not ids:
        return set()
    rows = db.execute(
        f"SELECT id FROM chunks WHERE user_id=? AND id IN ({slots(ids)})",
        (scope, *ids),
    ).fetchall()
    return {str(row[0]) for row in rows}


def _gated_facts(
    db: sqlite3.Connection,
    scope: str,
    hits: list[SearchHit],
    *,
    policy: SearchPolicy,
    query: str,
    valid_at: str | None,
    known_rev: int | None,
) -> list[SearchHit]:
    """事实层补查证据过闸门: 与事实视图同一套核对, 补查之后仍须满足有效性要求."""
    claims = policy.scope_revision > 0
    if policy.support_state:
        kept, _dropped = gate_fact_hits(
            db, scope, hits, valid_at=valid_at, known_rev=known_rev, claims=claims, query=query
        )
        return kept
    if claims:
        return visible_fact_hits(
            db, scope, hits, valid_at=valid_at, known_rev=known_rev, query=query
        )
    return hits


def _close_gap(adjusted: dict[str, float], candidates: Sequence[RecheckCandidate]) -> None:
    """排序缺口: 首轮里较旧的值排在较新的值之前, 调换两者的名次."""
    for pair in conflict_pairs(candidates):
        if not (ordered_by_revision(pair) and ordering_inverted(pair, candidates)):
            continue
        left, right = pair
        newer, older = (left, right) if left.revision >= right.revision else (right, left)
        if newer.source_id in adjusted and older.source_id in adjusted:
            adjusted[newer.source_id] = max(
                adjusted[newer.source_id], adjusted[older.source_id] + STEP
            )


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
) -> CandidateSet:
    """对闸门之后的首轮候选做一次补查, 返回调整后的候选 (见模块说明)."""
    ordered = sorted(ranks, key=lambda item: (-ranks[item], item))[:MAX_CANDIDATES]
    if not ordered:
        return CandidateSet(ranks, features)
    candidates, texts = _candidates(store.db, scope, ordered, ranks, gate)
    report = recheck_candidates(
        query,
        candidates,
        SqliteRecheckLookup(store, scope),
        budget=RecheckBudget(),
        known_rev=known_rev,
        valid_at=valid_at,
        limit=top_k,
    )
    merge = report.merge
    superseded = set(merge.superseded_ids)
    adjusted = {item: score for item, score in ranks.items() if item not in superseded}
    _close_gap(adjusted, candidates)
    extras = [item for item in merge.ordered if item.origin == "extra"]
    chunks = _chunk_ids(store.db, scope, [item.source_id for item in extras])
    admitted = set(chunks) - policy_gate(
        store.db,
        scope,
        sorted(chunks),
        policy=policy,
        query=query,
        valid_at=valid_at,
        known_rev=known_rev,
    ).dropped
    top = max(adjusted.values(), default=0.0)
    bottom = min(adjusted.values(), default=0.0)
    lead = tail = 0
    facts: list[tuple[str, SearchHit, str]] = []
    for item in extras:
        if item.source_id in admitted:
            if item.role == CORRECTION:
                lead += 1
                adjusted[item.source_id] = top + lead * STEP
            else:
                tail += 1
                adjusted[item.source_id] = bottom - tail * STEP
        elif item.source_id not in chunks:
            hit = SearchHit(
                item.source_id, f"[source={item.source_id}] {item.text}", item.score
            )
            facts.append((item.role, hit, claim_key("", item.text)[1]))
    kept = set(
        _gated_facts(
            store.db,
            scope,
            [hit for _, hit, _ in facts],
            policy=policy,
            query=query,
            valid_at=valid_at,
            known_rev=known_rev,
        )
    )
    # 事实层证据与切片是两种编址: 同一句话已经由保留下来的切片承载时不再重复交付
    # (02 的去重按来源 ID 与正文摘要, 分辨不了带 / 不带句末标点的同一句)。
    carried = _statements(
        [texts[item] for item in adjusted if item in texts]
        + [item.text for item in extras if item.source_id in admitted]
    )
    delivered = tuple(
        (role, hit) for role, hit, statement in facts if hit in kept and statement not in carried
    )
    observe_count("dmsa.recheck.added", len(merge.added_ids))
    observe_count("dmsa.recheck.corrected", merge.corrections)
    return CandidateSet(adjusted, features, delivered, report)


def _statements(texts: Iterable[str]) -> set[str]:
    """返回这些正文里各行的话 (按定位键归一, 句末标点有无不算两句)."""
    return {claim_key("", line)[1] for text in texts for line in text.splitlines() if line.strip()}


def merge_fact_hits(
    hits: list[SearchHit],
    extra_hits: Sequence[tuple[str, SearchHit]],
    top_k: int,
    max_chars: int,
) -> list[SearchHit]:
    """把事实层补查证据插进装包结果: 明确更正排最前, 其余只填空位.

    总条数不超过 ``top_k``。明确更正取代了已被让位的首轮证据, 条数已满时由末尾 (名次
    最低的证据) 让位; 追加的证据不挤掉首轮证据, 只在有空位且放得进字符预算时才接在
    后面。
    """
    if not extra_hits:
        return hits
    merged = list(hits)
    front = 0
    for role, hit in extra_hits:
        if role == CORRECTION:
            if len(merged) >= top_k:
                merged.pop()
            merged.insert(front, hit)
            front += 1
            continue
        used = sum(len(item.content) for item in merged)
        if len(merged) >= top_k or (max_chars > 0 and used + len(hit.content) > max_chars):
            continue
        merged.append(hit)
    return merged


__all__ = ["CandidateSet", "merge_fact_hits", "recheck_stage"]
