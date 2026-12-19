"""同一分区、同一原件、同一查询预算下的本地检索扩容测试。"""

from __future__ import annotations

import argparse
import json
import math
import platform
import tempfile
import time
from pathlib import Path

from dmsa.console.comparison.store import Json
from dmsa.memory import CodingMemory, SearchPolicy, SourceMessage

QUERIES = (
    "您以后选座是靠窗吗",
    "我今后的座位偏好是什么",
    "机场接送怎么安排",
    "酒店入住时要发票吗",
    "我经常选过道座位吗",
)


def measure(size: int, repeats: int) -> Json:
    """先写入同一批原件，再分别记录首次与热检索，包含空召回。"""
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "scale.db"
        memory = CodingMemory(path, policy=SearchPolicy())
        try:
            start = time.perf_counter()
            topics = (
                "座位",
                "住宿",
                "机场",
                "餐饮",
                "发票",
                "航班",
                "会议",
                "行李",
                "酒店",
                "打车",
            )
            for i in range(0, size, 100):
                batch = [
                    SourceMessage("user", f"行程{j}的{topics[j % 10]}记录，请核对订单号{j}。")
                    for j in range(i, min(i + 100, size))
                ]
                memory.add(f"request-{i}", "one-user", f"session-{i}", batch)
            elapsed = time.perf_counter() - start
            count = memory.store.db.execute("SELECT count(*) FROM chunks").fetchone()[0]
            memory.store.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            row: Json = {
                "messages": size,
                "chunks": count,
                "db_bytes": path.stat().st_size,
                "write_per_sec": round(size / elapsed, 1),
            }
            for name in ("legacy", "cjk23"):
                policy = SearchPolicy(cjk_bigrams=name == "cjk23", dense_weight=0, max_tokens=1200)
                latencies = []
                returned = 0
                for step in range(repeats + 1):
                    t = time.perf_counter()
                    hits = memory.search(QUERIES[step % len(QUERIES)], "one-user", 5, policy)
                    ms = round((time.perf_counter() - t) * 1000, 3)
                    if not step:
                        first = ms
                    else:
                        latencies.append(ms)
                        returned += len(hits)
                latencies.sort()
                row[name] = {
                    "first_ms": first,
                    "returned": returned,
                    **{
                        f"p{p}_ms": latencies[math.ceil(p * repeats / 100) - 1]
                        for p in (50, 95, 99)
                    },
                }
            return row
        finally:
            memory.close()


def main() -> None:
    """只输出聚合数据。"""
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--repeats", type=int, default=100)
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("repeats must be positive")
    report: Json = {
        "official_score": None,
        "platform": platform.platform(),
        "python": platform.python_version(),
        "repeats": args.repeats,
        "top_k": 5,
        "models": False,
        "rows": [],
    }
    for size in (10, 100, 1000, 10000):
        report["rows"].append(measure(size, args.repeats))
        args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
