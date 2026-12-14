"""稠密 ANN 与精确扫描同题对照, 以及 10k/100k/1M 切片的 P95 延迟曲线.

合成语料用确定性哈希嵌入器自建(见 ``benchmarks.coding.ann_corpus``): 每题植入
2 条共享主题词的目标切片, 其余为互不重叠的噪声切片, 同一批问题分别走 Qdrant
本地 ANN 与 SQLite 精确余弦扫描, 测量两侧 recall@5、top-5 重合与逐问延迟; 再按
10k/100k/1M 切片规模测 P95. 精确扫描受 ``SearchPolicy.dense_scan_limit`` 上限
(最大 100000)约束, 超过即 ``DenseScopeTooLargeError``, 这是产品既有边界, 曲线
上如实记录而不是绕过.

合成语料只证明两条通路可对照, 不估计真实分布; ``official_score`` 恒为 null.

用法::

    python -m benchmarks.coding.ann_vs_exact [--sizes 10000,100000,1000000] [--out ...]
"""

from __future__ import annotations

import argparse
import json
import math
import statistics
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

from benchmarks.coding.ann_corpus import (
    HashingEmbedder,
    query_text,
    write_corpus,
)
from dmsa.errors import DMSAError
from dmsa.memory import CodingMemory, SearchPolicy
from dmsa.memory.coding.models import DenseScopeTooLargeError
from dmsa.memory.coding.vector_index import QdrantVectorIndex

TOP_K = 5
DEFAULT_SIZES: tuple[int, ...] = (10_000, 100_000)
DEFAULT_PAIRED_SIZE = 2_000
DEFAULT_TOPICS = 20
DEFAULT_LAT_QUERIES = 40
DENSE_SCAN_MAX = 100_000
SUPPORT = "synthetic_mechanism_only"
VERDICT = (
    "确定性哈希嵌入合成语料上 ANN 与精确扫描同题对照, 并给出各规模查询 P95; "
    "真实语料召回一致性与 1.8B token 容量未测, 不作为生产容量结论"
)


def _percentiles(samples_ms: list[float]) -> dict[str, float]:
    """给出 P50/P95 延迟(毫秒)."""
    ordered = sorted(samples_ms)
    return {
        "p50_ms": round(statistics.median(ordered), 3),
        "p95_ms": round(ordered[max(0, math.ceil(len(ordered) * 0.95) - 1)], 3),
    }


def _query_arms(
    memory: CodingMemory,
    scope: str,
    query: str,
    policy: SearchPolicy,
    k: int,
) -> tuple[list[str], list[str], float, float]:
    """同一问题分别走精确扫描与 ANN, 返回两侧 top-k 与各自延迟."""
    vector = memory.retriever.query_vector(query)
    if vector is None:
        raise DMSAError("deterministic embedder must not degrade")
    start = time.perf_counter()
    exact_rows = memory.retriever.dense_scan_scores(scope, vector, policy)
    exact_ms = (time.perf_counter() - start) * 1000
    exact_ids = [str(row["id"]) for row, _ in exact_rows[:k]]
    start = time.perf_counter()
    ann_ids = list(memory.retriever.dense_index_ids(scope, vector, policy, limit=k))
    ann_ms = (time.perf_counter() - start) * 1000
    return exact_ids, ann_ids, exact_ms, ann_ms


def measure_paired(
    memory: CodingMemory,
    scope: str,
    gold: dict[int, tuple[str, ...]],
    policy: SearchPolicy,
    k: int = TOP_K,
) -> dict[str, Any]:
    """同题对照: 两侧 recall@5、top-5 重合率与逐问延迟."""
    exact_hits: list[int] = []
    ann_hits: list[int] = []
    overlaps: list[float] = []
    exact_lat: list[float] = []
    ann_lat: list[float] = []
    order_changes = 0
    for topic, relevant in gold.items():
        exact_ids, ann_ids, exact_ms, ann_ms = _query_arms(
            memory, scope, query_text(topic), policy, k
        )
        exact_hits.append(len(set(exact_ids) & set(relevant)))
        ann_hits.append(len(set(ann_ids) & set(relevant)))
        overlaps.append(len(set(exact_ids) & set(ann_ids)) / k)
        if exact_ids != ann_ids:
            order_changes += 1
        exact_lat.append(exact_ms)
        ann_lat.append(ann_ms)
    queries = len(gold)
    gold_each = len(next(iter(gold.values())))
    return {
        "queries": queries,
        "gold_per_query": gold_each,
        "exact_recall_at_k": round(sum(exact_hits) / (queries * gold_each), 4),
        "ann_recall_at_k": round(sum(ann_hits) / (queries * gold_each), 4),
        "top_k_overlap_mean": round(sum(overlaps) / queries, 4),
        "queries_with_different_top_k": order_changes,
        "exact_latency": _percentiles(exact_lat),
        "ann_latency": _percentiles(ann_lat),
    }


def run_curve(
    raw_dir: Path,
    size: int,
    topics: int,
    lat_queries: int,
    k: int = TOP_K,
    qdrant_url: str | None = None,
) -> dict[str, Any]:
    """单规模曲线: 装载后对两类问题测双臂延迟与召回."""
    scope = f"curve-{size}"
    policy = SearchPolicy(dense_scan_limit=min(DENSE_SCAN_MAX, max(10_000, size)))
    index = QdrantVectorIndex(
        "http://local", client=_qdrant_client(raw_dir / f"qdrant-{size}", qdrant_url)
    )
    memory = CodingMemory(raw_dir / f"curve-{size}.sqlite", HashingEmbedder(), vector_index=index)
    try:
        start = time.perf_counter()
        gold = write_corpus(memory, scope, size, topics)
        load_seconds = round(time.perf_counter() - start, 2)
        actual = int(
            memory.store.db.execute(
                "SELECT COUNT(*) FROM chunks WHERE user_id=?", (scope,)
            ).fetchone()[0]
        )
        exact_lat: list[float] = []
        ann_lat: list[float] = []
        exact_hits: list[int] = []
        ann_hits: list[int] = []
        exact_status = "ok"
        for shot in range(lat_queries):
            topic = (shot % topics) + 1
            relevant = gold[topic]
            vector = memory.retriever.query_vector(query_text(topic))
            if vector is None:
                raise DMSAError("deterministic embedder must not degrade")
            start = time.perf_counter()
            try:
                exact_rows = memory.retriever.dense_scan_scores(scope, vector, policy)
                exact_ids = [str(row["id"]) for row, _ in exact_rows[:k]]
                exact_hits.append(len(set(exact_ids) & set(relevant)))
            except DenseScopeTooLargeError:
                exact_status = "dense_scope_too_large_by_design"
                exact_ids = []
            exact_lat.append((time.perf_counter() - start) * 1000)
            start = time.perf_counter()
            ann_ids = list(memory.retriever.dense_index_ids(scope, vector, policy, limit=k))
            ann_lat.append((time.perf_counter() - start) * 1000)
            ann_hits.append(len(set(ann_ids) & set(relevant)))
        gold_each = len(next(iter(gold.values())))
        row: dict[str, Any] = {
            "target_chunks": size,
            "actual_chunks": actual,
            "load_seconds": load_seconds,
            "queries": lat_queries,
            "exact": _percentiles(exact_lat) | {"status": exact_status},
            "ann": _percentiles(ann_lat) | {"status": "ok"},
            "ann_recall_at_k": round(sum(ann_hits) / (lat_queries * gold_each), 4),
        }
        if exact_status == "ok":
            row["exact_recall_at_k"] = round(
                sum(exact_hits) / (lat_queries * gold_each), 4
            )
        return row
    finally:
        memory.close()
        index.close()


def _qdrant_client(path: Path, url: str | None = None) -> Any:
    """创建 Qdrant 客户端: 传 url 用服务端模式, 否则本地文件模式; 缺依赖时给安装指引."""
    try:
        from qdrant_client import QdrantClient
    except ImportError as exc:
        raise DMSAError("install hermetic-dmsa[vector] for Qdrant support") from exc
    if url:
        return QdrantClient(url=url, timeout=60)
    return QdrantClient(path=str(path))


def run_paired(
    raw_dir: Path,
    corpus_size: int,
    topics: int,
    k: int = TOP_K,
    qdrant_url: str | None = None,
) -> dict[str, Any]:
    """同题对照主体: 单语料双臂检索."""
    scope = "paired"
    index = QdrantVectorIndex(
        "http://local", client=_qdrant_client(raw_dir / "qdrant-paired", qdrant_url)
    )
    memory = CodingMemory(raw_dir / "paired.sqlite", HashingEmbedder(), vector_index=index)
    try:
        gold = write_corpus(memory, scope, corpus_size, topics)
        return {
            "corpus_chunks": int(
                memory.store.db.execute(
                    "SELECT COUNT(*) FROM chunks WHERE user_id=?", (scope,)
                ).fetchone()[0]
            )
        } | measure_paired(memory, scope, gold, SearchPolicy(), k)
    finally:
        memory.close()
        index.close()


def run(
    sizes: tuple[int, ...] = DEFAULT_SIZES,
    paired_size: int = DEFAULT_PAIRED_SIZE,
    topics: int = DEFAULT_TOPICS,
    lat_queries: int = DEFAULT_LAT_QUERIES,
    qdrant_url: str | None = None,
) -> dict[str, Any]:
    """先做同题对照, 再逐规模跑延迟曲线; 不改写任何既有结果."""
    curves: dict[str, Any] = {}
    with tempfile.TemporaryDirectory() as raw:
        raw_dir = Path(raw)
        paired = run_paired(raw_dir, paired_size, topics, qdrant_url=qdrant_url)
        for size in sizes:
            try:
                curves[str(size)] = run_curve(
                    raw_dir, size, topics, lat_queries, qdrant_url=qdrant_url
                )
            # 单规模失败如实记录, 不拖垮其余曲线
            except Exception as exc:
                curves[str(size)] = {
                    "target_chunks": size,
                    "status": "failed",
                    "error": f"{type(exc).__name__}: {exc}",
                }
    return {
        "schema_version": 1,
        "bench": "ann-vs-exact",
        "evaluation_type": "synthetic_proxy_not_official",
        "official_score": None,
        "support": SUPPORT,
        "qdrant_backend": "server" if qdrant_url else "local_file",
        "embedder": {"name": HashingEmbedder.name, "dimension": HashingEmbedder.dimension},
        "top_k": TOP_K,
        "dense_scan_limit_max": DENSE_SCAN_MAX,
        "paired": paired,
        "curves": curves,
        "verdict": VERDICT,
    }


def main(argv: list[str] | None = None) -> int:
    """打印报告, 可选写入 JSON。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--sizes", type=str, default=",".join(str(s) for s in DEFAULT_SIZES))
    parser.add_argument("--paired-size", type=int, default=DEFAULT_PAIRED_SIZE)
    parser.add_argument("--topics", type=int, default=DEFAULT_TOPICS)
    parser.add_argument("--lat-queries", type=int, default=DEFAULT_LAT_QUERIES)
    parser.add_argument(
        "--qdrant-url",
        default=None,
        help="Qdrant 服务端地址(如 http://localhost:42817); 缺省为本地文件模式",
    )
    args = parser.parse_args(argv)
    sizes = tuple(int(part) for part in args.sizes.split(",") if part.strip())
    payload = json.dumps(
        run(sizes, args.paired_size, args.topics, args.lat_queries, args.qdrant_url),
        ensure_ascii=False,
        indent=2,
    )
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(payload + "\n", encoding="utf-8")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    print(payload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
