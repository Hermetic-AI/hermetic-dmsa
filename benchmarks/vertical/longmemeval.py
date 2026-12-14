"""LongMemEval 检索层评测（不调用任何模型）.

把每题的 haystack 会话写入 DMSA，再用问题做检索，检查 ``answer_session_ids``
对应的证据会话是否进入 top-k。三个臂：

- ``sparse``：现状库级检索（无 embedding，只有词面与精确通道）。
- ``sparse_as_of``：同一次写入后，按题目日期对应的写入序号做 as-of 回看。
- ``recency``：不检索，直接返回最近的若干会话，作为零成本基线。

边界声明：只测检索层，不生成回答、不调用模型、不产生任何官方成绩；
``official_score`` 恒为 ``None``。
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from benchmarks.vertical.lme_ingest import ingest_record as ingest_record
from benchmarks.vertical.lme_ingest import parse_day as parse_day
from benchmarks.vertical.lme_ingest import session_messages as session_messages
from dmsa.memory import CodingMemory, SearchPolicy
from dmsa.memory.coding.models import Embedder
from dmsa.memory.coding.temporal import AsOf

ARMS = ("sparse", "sparse_as_of", "hybrid", "recency")
_SPARSE_ONLY = SearchPolicy(dense_weight=0.0)
# scope 前缀必须与问答侧一致：切片 id 由 sha256(scope, request_id, ordinal) 生成，
# scope 不同会让 id 相关的并列排序发生变化，导致检索层与问答层的证据无法逐题对齐。
SCOPE_PREFIX = "lme"
REQUIRED_FIELDS = (
    "question_id",
    "question_type",
    "question",
    "question_date",
    "answer_session_ids",
    "haystack_session_ids",
    "haystack_dates",
    "haystack_sessions",
)


def load_dataset(path: str | Path) -> list[dict[str, Any]]:
    """载入并校验 LongMemEval 清单."""
    records = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(records, list) or not records:
        raise ValueError("dataset must be a nonempty list")
    for record in records:
        missing = [field for field in REQUIRED_FIELDS if field not in record]
        if missing:
            raise ValueError(f"record missing fields: {missing}")
        sizes = {
            len(record["haystack_session_ids"]),
            len(record["haystack_dates"]),
            len(record["haystack_sessions"]),
        }
        if len(sizes) != 1:
            raise ValueError("haystack session fields must align in length")
        if not record["answer_session_ids"]:
            raise ValueError("answer_session_ids must be nonempty")
    return records


def chunk_sessions(memory: CodingMemory, scope: str) -> dict[str, str]:
    """读取切片到会话的映射，用于把检索命中还原成会话."""
    rows = memory.store.db.execute(
        "SELECT id, session_id FROM chunks WHERE user_id=?", (scope,)
    ).fetchall()
    return {str(row[0]): str(row[1]) for row in rows}


def rank_sessions(hits: Any, mapping: dict[str, str]) -> list[str]:
    """把命中切片还原成去重后的会话序列（保持排名顺序）."""
    ranked: list[str] = []
    for hit in hits:
        session_id = mapping.get(str(hit.id))
        if session_id and session_id not in ranked:
            ranked.append(session_id)
    return ranked


def recency_sessions(record: dict[str, Any], limit: int) -> list[str]:
    """零成本基线：按日期倒序返回最近的会话."""
    ids = record["haystack_session_ids"]
    dates = record["haystack_dates"]
    order = sorted(
        range(len(ids)),
        key=lambda index: (parse_day(dates[index]) or (0, 0, 0, 0, 0), index),
        reverse=True,
    )
    return [str(ids[index]) for index in order[:limit]]


def _metrics(ranked: list[str], gold: set[str], top_ks: tuple[int, ...]) -> dict[str, Any]:
    """计算单题单臂的召回指标."""
    first = next((index + 1 for index, sid in enumerate(ranked) if sid in gold), None)
    result: dict[str, Any] = {"first_gold_rank": first, "recall_any": {}, "recall_all": {}}
    for k in top_ks:
        top = set(ranked[:k])
        result["recall_any"][str(k)] = bool(top & gold)
        result["recall_all"][str(k)] = bool(gold) and gold <= top
    return result


def evaluate_record(
    record: dict[str, Any],
    *,
    top_ks: tuple[int, ...],
    arms: tuple[str, ...],
    chronological: bool = True,
    embedder: Embedder | None = None,
    keep_hits: bool = False,
    hit_chars: int = 4000,
) -> dict[str, Any]:
    """单题评测：独立内存库写入后逐臂检索.

    ``embedder`` 给定时，``hybrid`` 用默认策略（含稠密通道），``sparse`` 与
    ``sparse_as_of`` 用 ``dense_weight=0`` 做同库配对消融，避免二次写入。
    """
    unknown = [arm for arm in arms if arm not in ARMS]
    if unknown:
        raise ValueError(f"unknown arms: {unknown}")
    if "hybrid" in arms and embedder is None:
        raise ValueError("hybrid arm requires an embedder")
    scope = f"{SCOPE_PREFIX}-{record['question_id']}"
    max_k = max(top_ks)
    calls_before = int(getattr(embedder, "calls", 0) or 0)
    texts_before = int(getattr(embedder, "texts", 0) or 0)
    memory = CodingMemory(":memory:", embedder=embedder)
    try:
        started = time.perf_counter()
        info = ingest_record(memory, scope, record, chronological=chronological)
        ingest_ms = round((time.perf_counter() - started) * 1000, 2)
        mapping = chunk_sessions(memory, scope)
        gold = {str(item) for item in record["answer_session_ids"]}
        row: dict[str, Any] = {
            "question_id": record["question_id"],
            "question_type": record["question_type"],
            "n_sessions": info["n_sessions"],
            "n_gold": len(gold),
            "n_chunks": len(mapping),
            "admitted": info["admitted"],
            "admission_reasons": info["reasons"],
            "as_of_revision": info["as_of_revision"],
            "ingest_ms": ingest_ms,
            "arms": {},
        }
        for arm in arms:
            started = time.perf_counter()
            hits: Any = None
            if arm == "recency":
                ranked = recency_sessions(record, max_k)
            elif arm == "hybrid":
                hits = memory.search(record["question"], scope, max_k)
                ranked = rank_sessions(hits, mapping)
            elif arm == "sparse":
                policy = _SPARSE_ONLY if embedder is not None else None
                hits = memory.search(record["question"], scope, max_k, policy=policy)
                ranked = rank_sessions(hits, mapping)
            else:
                policy = _SPARSE_ONLY if embedder is not None else None
                hits = memory.search_as_of(
                    record["question"],
                    scope,
                    max_k,
                    AsOf(revision=info["as_of_revision"]),
                    policy=policy,
                ).hits
                ranked = rank_sessions(hits, mapping)
            arm_row: dict[str, Any] = {
                "ranked": ranked[:max_k],
                "search_ms": round((time.perf_counter() - started) * 1000, 2),
                **_metrics(ranked, gold, top_ks),
            }
            if keep_hits and hits is not None:
                arm_row["hits"] = [
                    {"score": round(float(hit.score), 6), "content": str(hit.content)[:hit_chars]}
                    for hit in hits
                ]
            row["arms"][arm] = arm_row
        row["embedding_calls"] = int(getattr(embedder, "calls", 0) or 0) - calls_before
        row["embedding_texts"] = int(getattr(embedder, "texts", 0) or 0) - texts_before
        return row
    finally:
        memory.close()


def _summarize(rows: list[dict[str, Any]], arm: str, top_ks: tuple[int, ...]) -> dict[str, Any]:
    """汇总一个子集的检索指标."""
    count = len(rows)
    if not count:
        return {"task_count": 0}
    summary: dict[str, Any] = {"task_count": count}
    for k in top_ks:
        key = str(k)
        summary[f"recall_any@{k}"] = round(
            sum(1 for row in rows if row["arms"][arm]["recall_any"][key]) / count, 4
        )
        summary[f"recall_all@{k}"] = round(
            sum(1 for row in rows if row["arms"][arm]["recall_all"][key]) / count, 4
        )
    ranks = [row["arms"][arm]["first_gold_rank"] for row in rows]
    summary["mrr"] = round(sum((1.0 / rank) if rank else 0.0 for rank in ranks) / count, 4)
    summary["mean_search_ms"] = round(
        sum(row["arms"][arm]["search_ms"] for row in rows) / count, 2
    )
    return summary


def aggregate(
    rows: list[dict[str, Any]], top_ks: tuple[int, ...], arms: tuple[str, ...]
) -> dict[str, Any]:
    """汇总整体与按题型分层的指标."""
    overall = {arm: _summarize(rows, arm, top_ks) for arm in arms}
    by_type: dict[str, Any] = {}
    for question_type in sorted({row["question_type"] for row in rows}):
        subset = [row for row in rows if row["question_type"] == question_type]
        by_type[question_type] = {arm: _summarize(subset, arm, top_ks) for arm in arms}
    return {"overall": overall, "by_question_type": by_type}
