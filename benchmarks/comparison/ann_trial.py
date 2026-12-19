"""临时本机 Qdrant 与精确余弦对照。随机单位向量只用于索引误差，不代表语义质量。"""

import json
import sys
import time
from statistics import median

import numpy as np
from qdrant_client import QdrantClient
from qdrant_client.http.models import HnswConfigDiff, OptimizersConfigDiff

from dmsa.errors import ConfigError
from dmsa.memory.coding.vector_index import QdrantVectorIndex


def compare(port: int) -> dict[str, float]:
    """只允许在空的回环实验实例内建立临时集合。"""
    client = QdrantClient(url=f"http://127.0.0.1:{port}", timeout=60)
    if client.get_collections().collections:
        raise ConfigError("请使用空的临时 Qdrant 实例")
    index = QdrantVectorIndex("", client=client)
    fp = "synthetic-unit-128-v1"
    rng = np.random.default_rng(1218)
    rows = rng.standard_normal((100000, 128), dtype=np.float32)
    rows /= np.linalg.norm(rows, axis=1, keepdims=True)
    queries = rng.standard_normal((32, 128), dtype=np.float32)
    queries /= np.linalg.norm(queries, axis=1, keepdims=True)
    try:
        start = time.monotonic()
        collection = index._ensure_collection(fp, 128)
        client.update_collection(
            collection,
            optimizers_config=OptimizersConfigDiff(indexing_threshold=0),
            hnsw_config=HnswConfigDiff(full_scan_threshold=10),
        )
        for i in range(0, len(rows), 512):
            batch = rows[i : i + 512]
            index.upsert("a", fp, [str(i + j) for j in range(len(batch))], batch.tolist())
        index.upsert("b", fp, [f"private-{j}" for j in range(len(queries))], queries.tolist())
        client.update_collection(
            collection, optimizers_config=OptimizersConfigDiff(indexing_threshold=1000)
        )
        deadline = time.monotonic() + 240
        while time.monotonic() < deadline:
            info = client.get_collection(collection)
            if (info.indexed_vectors_count or 0) >= 99000 and info.status == "green":
                break
            time.sleep(2)
        else:
            raise ConfigError("Qdrant 索引尚未就绪")
        build = time.monotonic() - start
        exact = np.argsort(-(queries @ rows.T), axis=1)[:, :5]
        matches = 0
        times = []
        for query, gold in zip(queries, exact, strict=True):
            start = time.monotonic()
            found = index.search("a", fp, query.tolist(), 5)
            times.append((time.monotonic() - start) * 1000)
            if any(k.startswith("private") for k in found) or len(found) != 5:
                raise ConfigError("分区隔离或数量不符")
            matches += len(set(found) & set(map(str, gold)))
        return {
            "indexed": float(info.indexed_vectors_count or 0),
            "build_s": build,
            "matches": matches,
            "targets": 160,
            "recall5": matches / 160,
            "p50": median(times),
            "p95": sorted(times)[30],
        }
    finally:
        index.close()


if __name__ == "__main__":
    sys.stdout.write(json.dumps(compare(int(sys.argv[1]))) + "\n")
