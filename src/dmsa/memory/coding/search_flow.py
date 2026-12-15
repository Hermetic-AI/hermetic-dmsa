"""检索主流程: 库内召回 → 外部向量化 → 稠密通道 → 调分装包.

普通检索与时序检索共用这一条主流程, 差别只在候选召回与证据扩展时带上时序
坐标, 因此两条路径的排序口径必然一致.

外部调用 (查询向量化、远端向量检索) 始终在数据库锁之外执行, 避免慢上游阻塞
同进程的其他写入与检索.

证据状态开关 (``SearchPolicy.support_state``) 打开时, 候选在召回之后、排序之前
先过一次有效性闸门: 承载的断言已不是现状的候选让出名额, 并做一次有界补位 ——
先排除失效区间再取候选, 而不是等装包时才剔除, 否则旧条目会先把名额占满。
条件化更新开关 (``SearchPolicy.scope_revision``) 单独打开时走同一个位置, 只是只按
方向 01 的可见性核对; 开关分派见 :func:`dmsa.memory.kernel.support_policy_gate.policy_gate`。
库内证据复查开关 (``SearchPolicy.recheck``) 打开时, 候选在闸门之后做一次有界补查
(:mod:`dmsa.memory.kernel.support_recheck`)。
"""

from __future__ import annotations

import sqlite3
from collections import abc
from contextlib import contextmanager
from dataclasses import replace

from dmsa.memory.coding.models import CodingMemoryError, SearchHit, SearchPolicy
from dmsa.memory.coding.recall import ChannelRecall, merge_channels
from dmsa.memory.coding.retrieval import CodingRetriever
from dmsa.memory.coding.storage import CodingStore
from dmsa.memory.coding.temporal import AsOf
from dmsa.memory.kernel.support_gate import GateResult
from dmsa.memory.kernel.support_policy_gate import policy_gate
from dmsa.memory.kernel.support_propagate import sync_support
from dmsa.memory.kernel.support_recheck import CandidateSet, merge_fact_hits, recheck_stage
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
    with timed("dmsa.search.latency"):
        hits = _run_search(store, retriever, policy, query, scope, top_k, as_of, valid_at)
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
) -> CandidateSet:
    """召回后先过有效性闸门; 有候选被剔除时多取一批补位, 原候选的名次不变."""
    if policy.support_state >= 2:
        sync_support(store.db, scope)
    known = as_of.revision if as_of is not None and as_of.revision is not None else None

    def check(ids: abc.Iterable[str]) -> GateResult:
        return policy_gate(
            store.db, scope, ids, policy=policy, query=query, valid_at=valid_at, known_rev=known
        )

    channels, features = retriever.collect_channels(query, scope, policy, as_of)
    seen = {item for channel in channels.values() for item in channel.ids}
    gate = check(seen)
    if gate.dropped:
        limit = min(1000, policy.candidate_limit + BACKFILL_PER_DROP * len(gate.dropped))
        wider = replace(policy, candidate_limit=limit)
        more, _ = retriever.collect_channels(query, scope, wider, as_of)
        gate = gate | _extend(store, scope, channels, more, seen, check)
    ranks = merge_channels(channels)
    for chunk in gate.dropped:
        ranks.pop(chunk, None)
    if not policy.recheck:
        return CandidateSet(ranks, features)
    return recheck_stage(
        store, scope, query, ranks, features, gate,
        policy=policy, valid_at=valid_at, known_rev=known, top_k=top_k,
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
) -> CandidateSet:
    """候选阶段: 按开关过闸门, 再按开关做一次库内补查 (02)."""
    if policy.support_state or policy.scope_revision:
        return _gated_candidates(store, retriever, policy, query, scope, top_k, as_of, valid_at)
    ranks, features = retriever.collect_candidates(query, scope, policy, as_of)
    if not policy.recheck:
        return CandidateSet(ranks, features)
    known = as_of.revision if as_of is not None and as_of.revision is not None else None
    return recheck_stage(
        store, scope, query, ranks, features, GateResult(),
        policy=policy, valid_at=valid_at, known_rev=known, top_k=top_k,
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
        candidates = _candidates(
            store, retriever, policy, query, scope, top_k, as_of, valid_at
        )
    vector = retriever.query_vector(query)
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
    with operation(store):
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
        )
    # 事实层的补查证据不是切片, 装包之后才插入 (明确更正在前, 总条数仍不超过 top_k)。
    return merge_fact_hits(hits, candidates.extra_hits, top_k, policy.max_chars)
