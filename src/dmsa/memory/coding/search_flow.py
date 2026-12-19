"""普通与时序检索共享授权、补查、装包及最终核验。外部向量化始终在锁外。"""

from __future__ import annotations

import sqlite3
from collections import abc
from contextlib import contextmanager
from dataclasses import replace

from dmsa.memory.coding.calendar_trial import coordinates
from dmsa.memory.coding.models import CodingMemoryError, SearchHit, SearchPolicy
from dmsa.memory.coding.preference_sources import _preference_sources
from dmsa.memory.coding.read_frame import ReadFrame
from dmsa.memory.coding.recall import ChannelRecall, merge_channels
from dmsa.memory.coding.retrieval import CodingRetriever
from dmsa.memory.coding.semantic_focus import apply_focus, rules, short_matches
from dmsa.memory.coding.storage import CodingStore
from dmsa.memory.coding.temporal import AsOf
from dmsa.memory.kernel.search_trace import mark, search
from dmsa.memory.kernel.support_gate import GateResult
from dmsa.memory.kernel.support_policy_gate import policy_gate
from dmsa.memory.kernel.support_propagate import sync_support
from dmsa.memory.kernel.support_recheck import CandidateSet, merge_fact_hits, recheck_stage
from dmsa.memory.kernel.support_store import history_floor
from dmsa.memory.kernel.verbatim_intent import request_scope
from dmsa.observability import observe_count, timed

# 时序检索时远端向量索引无法按时间过滤, 因此多取一些候选再按坐标收敛。
AS_OF_DENSE_WIDENING = 4
# 有界补位: 每剔除一条候选最多多取几个, 总候选数不超过策略上限。
BACKFILL_PER_DROP = 4


@contextmanager
def operation(store: CodingStore) -> abc.Iterator[None]:
    """同一连接的读取与事务互斥, 防止观察到未提交的部分请求."""
    with store.lock:
        try:
            yield
        except (sqlite3.Error, OverflowError) as exc:
            raise CodingMemoryError("coding memory database operation failed") from exc


def run_search(
    store: CodingStore,
    retriever: CodingRetriever,
    policy: SearchPolicy,
    query: str,
    scope: str,
    top_k: int,
    as_of: AsOf | None = None,
    *,
    valid_at: str | None = None,
) -> list[SearchHit]:
    """执行一次检索，并记录端到端延迟与交付条数。"""
    with timed("dmsa.search.latency"), search(), request_scope(query):
        hits = _run_search(store, retriever, policy, query, scope, top_k, as_of, valid_at)
        mark("rank.delivery", (hit.id for hit in hits))
        mark("delivery", (hit.id for hit in hits))
    # 交付条数直接对应平台写死的 top_k 契约，比排序质量更致命，必须可见。
    observe_count("dmsa.search.returned", len(hits))
    return hits


def _gated_candidates(
    store: CodingStore,
    retriever: CodingRetriever,
    policy: SearchPolicy,
    query: str,
    scope: str,
    top_k: int,
    as_of: AsOf | None,
    valid_at: str | None,
    frame: ReadFrame | None,
) -> CandidateSet:
    """召回后先过有效性闸门; 有候选被剔除时多取一批补位, 原候选的名次不变."""
    if policy.support_state >= 2:
        sync_support(store.db, scope)
    known = frame.known if frame else (as_of.revision if as_of else None)

    def check(ids: abc.Iterable[str]) -> GateResult:
        return policy_gate(
            store.db, scope, ids, policy=policy, query=query, valid_at=valid_at, known_rev=known
        )

    channels, features = retriever.collect_channels(query, scope, policy, as_of)
    if policy.scope_revision:
        sources = _preference_sources(
            store.db, scope, query, valid_at, as_of, policy.candidate_limit
        )
        mark("rank.preference", sources)
        if sources:
            channels["preference"] = ChannelRecall("preference", policy.sparse_weight, sources)
    seen = {item for channel in channels.values() for item in channel.ids}
    if not seen and (short := short_matches(store, scope, query, policy, as_of)):
        channels["short"] = ChannelRecall("short", policy.sparse_weight, short)
        seen.update(short)
    gate = check(seen)
    if gate.dropped:
        limit = min(1000, policy.candidate_limit + BACKFILL_PER_DROP * len(gate.dropped))
        wider = replace(policy, candidate_limit=limit)
        more, _ = retriever.collect_channels(query, scope, wider, as_of)
        gate = gate | _extend(store, scope, channels, more, seen, check)
    mark("recall", seen)
    mark("gate", gate.dropped, "invalid")
    ranks = merge_channels(channels)
    if frame and policy.support_state and gate.dropped:
        frame.remember_revocations(gate.dropped)
    for chunk in gate.dropped:
        ranks.pop(chunk, None)
    mark("gated", ranks)
    if not policy.recheck:
        return CandidateSet(ranks, features)
    if frame:
        frame.verify(ranks)
        ranks = {i: v for i, v in ranks.items() if i in frame}
    return recheck_stage(
        store,
        scope,
        query,
        ranks,
        features,
        gate,
        policy=policy,
        valid_at=valid_at,
        known_rev=known,
        top_k=top_k,
        allowed_ids=frame.allowed_ids if frame else None,
        epoch=frame.epoch if frame else None,
        budget=frame.budget if frame else None,
    )


def _candidates(
    store: CodingStore,
    retriever: CodingRetriever,
    policy: SearchPolicy,
    query: str,
    scope: str,
    top_k: int,
    as_of: AsOf | None,
    valid_at: str | None,
    frame: ReadFrame | None,
) -> CandidateSet:
    """候选阶段: 按开关过闸门, 再按开关做一次库内补查 (02)."""
    if policy.dense_only:
        from dmsa.memory.coding.ranking import query_features

        if policy.support_state >= 2:
            sync_support(store.db, scope)
        return CandidateSet({}, query_features(query))
    if policy.support_state or policy.scope_revision:
        return _gated_candidates(
            store, retriever, policy, query, scope, top_k, as_of, valid_at, frame
        )
    ranks, features = retriever.collect_candidates(query, scope, policy, as_of)
    mark("recall", ranks)
    if not policy.recheck:
        return CandidateSet(ranks, features)
    known = frame.known if frame else (as_of.revision if as_of else None)
    if frame:
        frame.verify(ranks)
        ranks = {i: v for i, v in ranks.items() if i in frame}
    return recheck_stage(
        store,
        scope,
        query,
        ranks,
        features,
        GateResult(),
        policy=policy,
        valid_at=valid_at,
        known_rev=known,
        top_k=top_k,
        allowed_ids=frame.allowed_ids if frame else None,
        epoch=frame.epoch if frame else None,
        budget=frame.budget if frame else None,
    )


def _extend(
    store: CodingStore,
    scope: str,
    channels: dict[str, ChannelRecall],
    more: dict[str, ChannelRecall],
    seen: set[str],
    check: abc.Callable[[abc.Iterable[str]], GateResult],
) -> GateResult:
    """把加宽召回带出来的新候选接在各通道末尾, 只核对新候选."""
    added: set[str] = set()
    for name, channel in channels.items():
        extended = more.get(name)
        if extended is None:
            continue
        fresh = [item for item in extended.ids if item not in seen and item not in added]
        added.update(fresh)
        if fresh:
            channels[name] = ChannelRecall(name, channel.weight, (*channel.ids, *fresh))
    seen.update(added)
    observe_count("dmsa.support.backfilled", len(added))
    return check(added)


def _run_search(
    store: CodingStore,
    retriever: CodingRetriever,
    policy: SearchPolicy,
    query: str,
    scope: str,
    top_k: int,
    as_of: AsOf | None = None,
    valid_at: str | None = None,
) -> list[SearchHit]:
    """检索主流程本体: 库内召回 → 外部向量化 → 稠密通道 → 调分装包."""
    with operation(store):
        epoch = store.revision(scope)
        as_of, valid_at = coordinates(store, scope, query, as_of, valid_at)
        if (
            as_of is not None
            and as_of.revision is not None
            and as_of.revision < history_floor(store.db, scope)
        ):
            return []
        frame = None
        day = valid_at
        active = rules(policy, query, day)
        if active or policy.recheck or policy.source_span or policy.evidence_sets:
            frame = ReadFrame.begin(store, scope, query, policy, top_k, as_of, valid_at)
            valid_at = frame.day
        candidates = _candidates(
            store, retriever, policy, query, scope, top_k, as_of, valid_at, frame
        )
        mark(
            "recheck" if policy.recheck and not policy.dense_only else "candidates",
            candidates.ranks,
        )
        if candidates.report:
            report = candidates.report
            mark(
                "lookup" if report.outcome.attempted else "lookup_skipped",
                report.merge.added_ids,
                report.stop_reason,
            )
        if frame:
            frame.narrow(candidates)
            mark("visibility", candidates.ranks)
            apply_focus(frame, candidates, active, day)
            if frame.focus is not None:
                mark("focus", candidates.ranks)
    vector = retriever.query_vector(query) if policy.dense_weight else None
    dense_rows: list[sqlite3.Row] = []
    if vector is not None and policy.dense_weight:
        if retriever.vector_index is not None:
            limit = policy.candidate_limit * (AS_OF_DENSE_WIDENING if as_of is not None else 1)
            ids = retriever.dense_index_ids(scope, vector, policy, limit)
            with operation(store):
                rows = store.rows_by_ids(scope, ids, as_of)
            by_id = {str(row["id"]): row for row in rows}
            dense_rows = [by_id[point_id] for point_id in ids if point_id in by_id]
        else:
            with operation(store):
                dense_rows = retriever.dense_scan_rows(scope, vector, policy, as_of)
        mark("rank.dense", (str(r["id"]) for r in dense_rows))
    with operation(store):
        if store.revision(scope) != epoch:
            return []
        if frame:
            frame.verify([*candidates.ranks, *(str(r["id"]) for r in dense_rows)])
            dense_rows = [r for r in dense_rows if str(r["id"]) in frame]
            for cid in list(candidates.ranks):
                if cid not in frame:
                    del candidates.ranks[cid]
        mark("verified", [*candidates.ranks, *(str(r["id"]) for r in dense_rows)])
        hits = retriever.assemble(
            query,
            scope,
            top_k,
            policy,
            candidates.ranks,
            candidates.features,
            dense_rows,
            as_of,
            valid_at=valid_at,
            frame=frame,
        )
        mark("rank.assembled", (hit.id for hit in hits))
        mark("assembled", (hit.id for hit in hits))
        if frame:
            merged = merge_fact_hits(
                hits, candidates.extra_hits, top_k, policy.max_chars, policy.max_tokens
            )
            return frame.finish(store, [hit for hit in merged if hit in hits])
        return hits if store.revision(scope) == epoch else []
