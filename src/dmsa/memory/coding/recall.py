"""候选召回通道: 精确、稀疏、子串、代码锚点与可选稠密."""

from __future__ import annotations

import math
import sqlite3
from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from dmsa.memory.adapters.invariant import PREFIX as INVARIANT_PREFIX
from dmsa.memory.adapters.invariant_examples import PREFIX as EXAMPLES_PREFIX
from dmsa.memory.adapters.ordered_equality import ordered_query
from dmsa.memory.adapters.sequence_examples import sequence_families
from dmsa.memory.coding.dispatch_store import invariant_origin
from dmsa.memory.coding.models import (
    CodingMemoryError,
    CodingMemoryValidationError,
    DenseScopeTooLargeError,
    Embedder,
    SearchPolicy,
)
from dmsa.memory.coding.packing import token_set as _tokens
from dmsa.memory.coding.ranking import QueryFeatures, query_features
from dmsa.memory.coding.storage import CodingStore
from dmsa.memory.coding.storage_queries import dense_candidates as dense_candidates_query
from dmsa.memory.coding.temporal import AsOf, as_of_filter
from dmsa.memory.coding.tokenize import query_terms
from dmsa.memory.coding.trials import active_trial
from dmsa.memory.coding.vector_index import VectorIndex
from dmsa.memory.kernel.search_trace import mark
from dmsa.observability import observe_count, timed

# 稠密通道名; 其余通道名在 collect_channels 里定义.
DENSE_CHANNEL = "dense"


@dataclass(frozen=True)
class ChannelRecall:
    """单个召回通道的结果: 通道名、权重与命中的切片顺序."""

    name: str
    weight: float
    ids: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        """返回可序列化的通道摘要."""
        return {"name": self.name, "weight": self.weight, "hits": len(self.ids)}


def add_channel(ranks: dict[str, float], weight: float, rows: list[sqlite3.Row]) -> None:
    """将单通道排名以 RRF 加入总分."""
    if weight == 0:
        return
    for rank, row in enumerate(rows, 1):
        key = str(row["id"])
        ranks[key] = ranks.get(key, 0.0) + weight / (60 + rank)


def merge_channels(channels: Mapping[str, ChannelRecall]) -> dict[str, float]:
    """把各通道命中按 RRF 合并成累计分数."""
    ranks: dict[str, float] = defaultdict(float)
    lexical: dict[str, float] = {}
    grouped = active_trial.get().grouped
    for channel in channels.values():
        if channel.weight == 0:
            continue
        for rank, chunk in enumerate(channel.ids, 1):
            score = channel.weight / (60 + rank)
            if grouped and channel.name in {"sparse", "substring", "cjk2", "short", "words"}:
                lexical[chunk] = max(lexical.get(chunk, 0.0), score)
            else:
                ranks[chunk] += score
    for chunk, score in lexical.items():
        ranks[chunk] += score
    return dict(ranks)


def collect_channels(
    store: CodingStore,
    query: str,
    user_id: str,
    policy: SearchPolicy,
    as_of: AsOf | None = None,
) -> tuple[dict[str, ChannelRecall], QueryFeatures]:
    """按通道分别召回, 保留每个通道的命中顺序供召回解释使用."""
    terms = tuple(_tokens(query))
    expanded = query_terms(query)
    raw = (
        (
            "exact",
            policy.exact_weight,
            store.exact_candidates(terms, user_id, policy.candidate_limit, as_of),
        ),
        (
            "sparse",
            policy.sparse_weight,
            store.sparse_candidates(expanded, user_id, policy.candidate_limit, as_of),
        ),
        (
            "substring",
            policy.sparse_weight,
            store.substring_candidates(expanded, user_id, policy.candidate_limit, as_of),
        ),
        (
            "anchor",
            policy.anchor_weight,
            store.anchor_candidates(expanded, user_id, policy.candidate_limit, as_of),
        ),
    )
    channels = {
        name: ChannelRecall(name=name, weight=weight, ids=tuple(str(row["id"]) for row in rows))
        for name, weight, rows in raw
    }
    if (
        policy.history_chain == 2
        and not any(channel.ids for channel in channels.values())
        and ordered_query(query)
    ):
        # 中英文可能毫无词面交集。只有一个可见来源时才补回，多来源沿用原排序。
        clause, params = as_of_filter("c", as_of)
        matches = store.db.execute(
            "SELECT DISTINCT t.cid FROM test_contracts t JOIN chunks c "
            "ON c.user_id=t.user_id AND c.id=t.cid WHERE t.user_id=? AND c.role='tool' "
            "AND t.family IN ('ordered.doc','ordered.assert')" + clause + " LIMIT 2",
            (user_id, *params),
        ).fetchall()
        if len(matches) == 1:
            channels["ordered"] = ChannelRecall("ordered", policy.exact_weight, (matches[0][0],))
    elif policy.history_chain == 2:
        receipts = tuple(
            dict.fromkeys(
                str(row["id"])
                for _, weight, rows in raw
                if weight
                for row in rows
                if str(row["text"]).startswith((INVARIANT_PREFIX, EXAMPLES_PREFIX))
            )
        )
        if receipts:
            families = sequence_families(query)
            if ordered_query(query):
                families.update(("ordered.doc", "ordered.assert"))
            origin = invariant_origin(store.db, user_id, receipts, as_of, tuple(sorted(families)))
            if origin and not any(origin in c.ids for c in channels.values()):
                channels["observed_test"] = ChannelRecall(
                    "observed_test", policy.exact_weight, (origin,)
                )
    if active_trial.get().segment and not policy.dense_only:
        from dmsa.memory.coding.word_trial import word_ids

        ids = word_ids(store.db, user_id, query, policy.candidate_limit, as_of)
        channels["words"] = ChannelRecall("words", policy.sparse_weight, ids)
    if policy.cjk_bigrams and not policy.dense_only:
        from dmsa.memory.coding.bigrams import recall_pairs

        pairs = recall_pairs(store, user_id, query, expanded, policy.candidate_limit, as_of)
        channels["cjk2"] = ChannelRecall("cjk2", policy.sparse_weight, pairs)
    for channel in channels.values():
        if channel.weight:
            mark("rank." + channel.name, channel.ids)
    return channels, query_features(query)


def collect_candidates(
    store: CodingStore,
    query: str,
    user_id: str,
    policy: SearchPolicy,
    as_of: AsOf | None = None,
) -> tuple[dict[str, float], QueryFeatures]:
    """只做库内召回, 返回通道分数与查询特征; 不含任何外部调用."""
    channels, features = collect_channels(store, query, user_id, policy, as_of)
    return merge_channels(channels), features


def query_vector(embedder: Embedder | None, query: str) -> tuple[float, ...] | None:
    """计算查询向量; 属于外部调用, 必须在数据库锁之外执行.

    嵌入服务故障或返回非法向量时返回 None, 让本次检索降级为纯稀疏通道而不是
    整条请求失败: 稠密缺失只影响排序, 拿不到任何证据影响的是结果. 降级次数计入
    ``dmsa.search.dense_degraded``, 不是静默的.
    """
    if embedder is None:
        return None
    query_embedder = getattr(embedder, "embed_query", None)
    try:
        # 只框住外部调用，校验失败不算上游慢。
        with timed("dmsa.embedding.query.latency"):
            vector = (
                tuple(float(value) for value in query_embedder(query))
                if callable(query_embedder)
                else embed_batch(embedder, [query])[0]
            )
        if (
            len(vector) != embedder.dimension
            or not all(math.isfinite(value) for value in vector)
            or not any(vector)
        ):
            raise CodingMemoryValidationError("embedder returned invalid query vector")
    except Exception:
        observe_count("dmsa.search.dense_degraded", 1)
        return None
    return vector


def embed_batch(embedder: Embedder, texts: list[str]) -> list[tuple[float, ...]]:
    """计算并校验批量向量."""
    try:
        with timed("dmsa.embedding.batch.latency"):
            values = embedder.embed_batch(texts)
        if not isinstance(values, (list, tuple)):
            values = list(values)
    except Exception as exc:
        raise CodingMemoryError("embedding provider operation failed") from exc
    observe_count("dmsa.embedding.batch.items", len(texts))
    if len(values) != len(texts):
        raise CodingMemoryValidationError("embedder returned wrong vector count")
    result = []
    for vector in values:
        try:
            item = tuple(float(value) for value in vector)
        except (TypeError, ValueError) as exc:
            raise CodingMemoryValidationError("embedder returned nonnumeric vector") from exc
        if (
            len(item) != embedder.dimension
            or not all(math.isfinite(value) for value in item)
            or not any(item)
        ):
            raise CodingMemoryValidationError("embedder returned invalid vector")
        result.append(item)
    return result


def cosine(left: tuple[float, ...], right: tuple[float, ...]) -> float:
    """计算余弦相似度."""
    dot = sum(a * b for a, b in zip(left, right, strict=True))
    return dot / (math.sqrt(sum(a * a for a in left)) * math.sqrt(sum(b * b for b in right)))


def dense_index_ids(
    vector_index: VectorIndex | None,
    fingerprint: str,
    user_id: str,
    vector: tuple[float, ...],
    policy: SearchPolicy,
    limit: int | None = None,
) -> tuple[str, ...]:
    """在远端向量索引里按 scope 过滤检索; 属于外部调用.

    远端索引没有时间维度, 时序检索只能多取候选再在本地按坐标收敛.
    """
    if vector_index is None:
        return ()
    try:
        with timed("dmsa.vector_index.latency"):
            found = tuple(
                vector_index.search(user_id, fingerprint, vector, limit or policy.candidate_limit)
            )
    except Exception as exc:
        raise CodingMemoryError("vector index search failed") from exc
    observe_count("dmsa.vector_index.returned", len(found))
    return found


def dense_scan_scores(
    store: CodingStore,
    user_id: str,
    fingerprint: str,
    vector: tuple[float, ...],
    policy: SearchPolicy,
    as_of: AsOf | None = None,
) -> list[tuple[sqlite3.Row, float]]:
    """在库内做有界稠密扫描, 同时给出每条候选的余弦相似度."""
    count, dense_candidates = dense_candidates_query(
        store.db, user_id, fingerprint, policy.dense_scan_limit, as_of
    )
    if count > policy.dense_scan_limit:
        raise DenseScopeTooLargeError(
            f"dense scan has {count} chunks; limit is {policy.dense_scan_limit}"
        )
    if any(len(stored) != len(vector) for _, stored in dense_candidates):
        raise CodingMemoryValidationError("stored vector dimension differs from embedder")
    scored = [(row, cosine(vector, stored)) for row, stored in dense_candidates]
    scored.sort(key=lambda item: (-item[1], str(item[0]["id"])))
    return scored[: policy.candidate_limit]


def dense_scan_rows(
    store: CodingStore,
    user_id: str,
    fingerprint: str,
    vector: tuple[float, ...],
    policy: SearchPolicy,
    as_of: AsOf | None = None,
) -> list[sqlite3.Row]:
    """在库内做有界稠密扫描; 只做库内读取."""
    return [row for row, _ in dense_scan_scores(store, user_id, fingerprint, vector, policy, as_of)]
