"""同 scope 多路召回、证据质量调分与装包的编排器."""

from __future__ import annotations

import sqlite3

from dmsa.memory.coding.derived_support import unsupported_derived
from dmsa.memory.coding.episode_store import superseded_map
from dmsa.memory.coding.evidence_pack import build_hits
from dmsa.memory.coding.experiences import applicability_adjustment, extract_experience_card
from dmsa.memory.coding.extraction import Chunk
from dmsa.memory.coding.models import (
    CodingMemoryValidationError,
    Embedder,
    SearchHit,
    SearchPolicy,
)
from dmsa.memory.coding.ranking import QueryFeatures, evidence_adjustment
from dmsa.memory.coding.read_frame import ReadFrame
from dmsa.memory.coding.recall import (
    ChannelRecall,
    add_channel,
    collect_candidates,
    collect_channels,
    dense_index_ids,
    dense_scan_rows,
    dense_scan_scores,
    embed_batch,
    query_vector,
)
from dmsa.memory.coding.snapshot import RepoSnapshot, stale_anchors
from dmsa.memory.coding.storage import CodingStore
from dmsa.memory.coding.temporal import AsOf, as_of_filter, visible_outcome
from dmsa.memory.coding.time_order import order
from dmsa.memory.coding.trials import active_trial, identifier_matches
from dmsa.memory.coding.trust import BASE_TRUST, trust_multiplier
from dmsa.memory.coding.trust_store import evicted_ids, trust_map
from dmsa.memory.coding.vector_codec import text_hash
from dmsa.memory.coding.vector_index import VectorIndex
from dmsa.memory.kernel.observations import condition_notes
from dmsa.memory.kernel.search_trace import mark
from dmsa.memory.kernel.selector import BUG, CHECK, discriminate

# 显式结果标签是排序先验: 声称成功的来源优先, 已观测失败的来源降权。
# 幅度与通道 RRF 分数同量级, 才能在通道排名接近时改变先后。
_OUTCOME_BONUS = {"reported_success": 0.02, "observed_failure": -0.008}
# lineage/验证强度先验的单步幅度: 与 RRF 相邻名次差 (~0.0025) 同量级,
# 只在同分附近改变先后, 不允许整体压过通道排名。
_VERIFICATION_DELTA = 0.01


class CodingRetriever:
    """基于稳定 RRF 和确定性证据预算的检索器."""

    def __init__(
        self, store: CodingStore, embedder: Embedder | None, vector_index: VectorIndex | None = None
    ) -> None:
        """初始化可选 dense 嵌入器."""
        self.store = store
        self.embedder = embedder
        self.vector_index = vector_index
        self.fingerprint = self._fingerprint(embedder) if embedder else None

    @staticmethod
    def _fingerprint(embedder: Embedder) -> str:
        """验证并获取明确的模型指纹."""
        fingerprint = getattr(embedder, "fingerprint", None) or getattr(embedder, "name", None)
        dimension = getattr(embedder, "dimension", None)
        if (
            not isinstance(fingerprint, str)
            or not fingerprint
            or type(dimension) is not int
            or dimension <= 0
        ):
            raise CodingMemoryValidationError(
                "embedder requires fingerprint/name and positive dimension"
            )
        return fingerprint

    def embed_new(self, texts: list[str]) -> list[tuple[float, ...]]:
        """计算批量向量, 同模型同正文的已算结果直接复用.

        同一段正文在同一模型下的向量必然相同, 因此按正文哈希复用不改变检索结果,
        只省掉重复的嵌入调用。评测语料里大量切片是重复的仓库文件片段, 实测可以
        省掉约一半的嵌入调用。
        """
        if self.embedder is None or not texts:
            return []
        digests = [text_hash(text) for text in texts]
        cached = self.store.cached_vectors(self.fingerprint or "", tuple(digests))
        # 批内相同正文只算一次。
        pending: dict[str, str] = {}
        for text, digest in zip(texts, digests, strict=True):
            if digest not in cached:
                pending.setdefault(digest, text)
        if pending:
            fresh = embed_batch(self.embedder, list(pending.values()))
            cached.update(zip(pending.keys(), fresh, strict=True))
        return [cached[digest] for digest in digests]

    def collect_candidates(
        self, query: str, user_id: str, policy: SearchPolicy, as_of: AsOf | None = None
    ) -> tuple[dict[str, float], QueryFeatures]:
        """只做库内召回, 返回通道分数与查询特征; 不含任何外部调用."""
        return collect_candidates(self.store, query, user_id, policy, as_of)

    def collect_channels(
        self, query: str, user_id: str, policy: SearchPolicy, as_of: AsOf | None = None
    ) -> tuple[dict[str, ChannelRecall], QueryFeatures]:
        """只做库内召回, 返回各通道的命中顺序; 供候选阶段的有效性闸门与补位使用."""
        return collect_channels(self.store, query, user_id, policy, as_of)

    def query_vector(self, query: str) -> tuple[float, ...] | None:
        """计算查询向量; 属于外部调用, 必须在数据库锁之外执行."""
        return query_vector(self.embedder, query)

    def dense_index_ids(
        self,
        user_id: str,
        vector: tuple[float, ...],
        policy: SearchPolicy,
        limit: int | None = None,
    ) -> tuple[str, ...]:
        """在远端向量索引里按 scope 过滤检索; 属于外部调用."""
        return dense_index_ids(
            self.vector_index, self.fingerprint or "", user_id, vector, policy, limit
        )

    def dense_scan_rows(
        self,
        user_id: str,
        vector: tuple[float, ...],
        policy: SearchPolicy,
        as_of: AsOf | None = None,
    ) -> list[sqlite3.Row]:
        """在库内做有界稠密扫描; 只做库内读取."""
        return dense_scan_rows(self.store, user_id, self.fingerprint or "", vector, policy, as_of)

    def dense_scan_scores(
        self,
        user_id: str,
        vector: tuple[float, ...],
        policy: SearchPolicy,
        as_of: AsOf | None = None,
    ) -> list[tuple[sqlite3.Row, float]]:
        """在库内做有界稠密扫描并同时给出余弦相似度; 只做库内读取."""
        return dense_scan_scores(self.store, user_id, self.fingerprint or "", vector, policy, as_of)

    def score_candidates(
        self,
        query: str,
        user_id: str,
        policy: SearchPolicy,
        ranks: dict[str, float],
        features: QueryFeatures,
        snapshot: RepoSnapshot | None,
        as_of: AsOf | None = None,
    ) -> None:
        """在基础分上叠加经验、结果、证据质量与信任调整; 就地更新 ranks."""
        card_rows = self.store.rows_by_ids(user_id, tuple(ranks), as_of)
        anchors_map = self.store.anchors_by_ids(user_id, tuple(ranks))
        superseded = (
            superseded_map(self.store, user_id, tuple(ranks), policy.lineage_window, as_of)
            if policy.lineage_window > 0
            else {}
        )
        checked: set[str] = set()
        if policy.verification_weight and ranks:
            slots = ",".join("?" for _ in ranks)
            clause, params = as_of_filter("c", as_of)
            state, dates = visible_outcome(as_of)
            checked = {
                r[0]
                for r in self.store.db.execute(
                    "SELECT DISTINCT f.chunk FROM evidence_fields f JOIN chunks c ON c.id=f.card "
                    "LEFT JOIN episode_versions v ON v.user_id=c.user_id AND v.card=c.id "
                    f"WHERE f.user_id=? AND {state}='reported_success' "
                    f"AND f.field IN ('patch','validation') AND f.chunk IN ({slots}) " + clause,
                    (user_id, *dates, *ranks, *params),
                )
            }
        bug_query = BUG.search(query) is not None
        for row in card_rows:
            text = str(row["text"])
            card = extract_experience_card(
                Chunk(
                    int(row["message_index"]),
                    int(row["start"]),
                    int(row["end"]),
                    text,
                    tuple(str(row["paths"]).split()),
                    tuple(str(row["symbols"]).split()),
                    str(row["outcome"]),
                )
            )
            key = str(row["id"])
            if active_trial.get().protect and identifier_matches(query, text):
                ranks[key] += 1.0
            ranks[key] = ranks.get(key, 0.0) + policy.experience_weight * (
                applicability_adjustment(query, card)
            )
            ranks[key] = ranks.get(key, 0.0) + policy.experience_weight * (
                0.008
                if bug_query and row["outcome"] == "observed_failure" and CHECK.search(text)
                else _OUTCOME_BONUS.get(str(row["outcome"]), 0.0)
            )
            # 证据质量调分按 adjustment_weight 缩放: 未缩放时调分项的量级远大于
            # 通道 RRF 分数在相邻名次之间的差, 会整体压过通道排名。
            quality = policy.experience_weight * policy.adjustment_weight
            ranks[key] = ranks.get(key, 0.0) + quality * evidence_adjustment(
                features, text, str(row["paths"]), str(row["symbols"])
            )
            if snapshot is not None and stale_anchors(snapshot, anchors_map.get(key, ())):
                ranks[key] = ranks.get(key, 0.0) - policy.stale_penalty
            unit = policy.adjustment_weight * _VERIFICATION_DELTA
            if key in superseded:
                # 有同源后继时降权, 幅度是验证加成的两倍; 默认关闭时不触发。
                ranks[key] = ranks.get(key, 0.0) - 2 * unit
            if key in checked:
                ranks[key] += policy.verification_weight * unit
        evicted = evicted_ids(self.store.db, user_id, tuple(ranks))
        # 来源全部失效的派生规则与被淘汰的条目同样对待, 不借派生条目重新进入检索。
        evicted |= unsupported_derived(self.store.db, user_id, tuple(ranks))
        trust = trust_map(self.store.db, user_id, tuple(ranks))
        for key in list(ranks):
            if key in evicted:
                ranks.pop(key, None)
                continue
            ranks[key] *= trust_multiplier(trust.get(key, BASE_TRUST), policy.trust_weight)

    def pack_hits(
        self,
        user_id: str,
        top_k: int,
        policy: SearchPolicy,
        ranks: dict[str, float],
        snapshot: RepoSnapshot | None,
        as_of: AsOf | None = None,
        *,
        query: str = "",
        notes: dict[str, str] | None = None,
        valid_at: str | None = None,
        frame: ReadFrame | None = None,
    ) -> list[SearchHit]:
        """按分数排序并装包, 返回带来源引用与定位信息的证据."""
        day = None if frame and not frame.explicit_day else valid_at
        ordered = order(self.store, user_id, query, ranks, as_of, day)
        return build_hits(
            self.store,
            user_id,
            ordered,
            ranks,
            top_k,
            policy,
            snapshot,
            as_of,
            query=query,
            notes=notes,
            valid_at=valid_at,
            **(frame.options(self.store) if frame else {}),
        )

    def assemble(
        self,
        query: str,
        user_id: str,
        top_k: int,
        policy: SearchPolicy,
        ranks: dict[str, float],
        features: QueryFeatures,
        dense_rows: list[sqlite3.Row],
        as_of: AsOf | None = None,
        *,
        valid_at: str | None = None,
        frame: ReadFrame | None = None,
    ) -> list[SearchHit]:
        """融合稠密通道、打经验分并装包; 只做库内读取."""
        if type(top_k) is not int or top_k < 1:
            raise CodingMemoryValidationError("top_k must be a positive integer")
        if dense_rows:
            add_channel(ranks, policy.dense_weight, dense_rows)
        mark("rank.fusion", sorted(ranks, key=lambda cid: (-ranks[cid], cid)))
        snapshot = self.store.load_snapshot(user_id)
        self.score_candidates(query, user_id, policy, ranks, features, snapshot, as_of)
        notes = discriminate(self.store, user_id, query, ranks, policy, as_of)
        if policy.observation_weight and BUG.search(query):
            observed = condition_notes(self.store, user_id, ranks, as_of, policy.observation_weight)
            notes.update(observed)
        return self.pack_hits(
            user_id,
            top_k,
            policy,
            ranks,
            snapshot,
            as_of,
            query=query,
            notes=notes,
            valid_at=valid_at,
            frame=frame,
        )
