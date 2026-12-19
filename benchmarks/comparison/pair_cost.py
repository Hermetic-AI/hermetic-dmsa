"""仅测 SQLite 原件写入、双字检索与索引体积。数据库位于临时目录。"""

import json
import sys
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter

from dmsa.errors import ConfigError
from dmsa.memory import retrieval_trial
from dmsa.memory.coding.bigrams import recall_pairs
from dmsa.memory.coding.pair_store import install
from dmsa.memory.coding.storage import CodingStore


def measure(path: Path, n: int, indexed: bool) -> dict[str, float]:
    """两种路径写入相同原件，计时后另做影子核对。"""
    store = CodingStore(path)
    db = store.db

    def write(start: int, count: int, scope: str = "a") -> None:
        with db:
            db.executemany(
                "INSERT INTO chunks VALUES(?,?, 'r','s',?,0,0,20,'user','','','',?,?)",
                (
                    (
                        f"{scope}{i}",
                        scope,
                        str(i),
                        "酒店安排机场接送服务" if i % 100 == 0 else f"第{i}条会议资料已归档",
                        scope,
                    )
                    for i in range(start, start + count)
                ),
            )
            db.execute(
                "INSERT OR REPLACE INTO scope_epochs(user_id,epoch) VALUES(?,?)",
                (scope, start + count),
            )

    def read(scope: str = "a") -> tuple[float, tuple[str, ...]]:
        t = perf_counter()
        ids = recall_pairs(store, scope, "酒店有没有接送服务", (), 40, None)
        return (perf_counter() - t) * 1000, ids

    try:
        if indexed:
            install(db)
        write(0, 1, "b")
        start = perf_counter()
        write(0, n)
        rate = n / (perf_counter() - start)
        size = (
            db.execute("PRAGMA page_count").fetchone()[0]
            * db.execute("PRAGMA page_size").fetchone()[0]
        )
        with retrieval_trial(incremental=indexed):
            cold, first = read()
            hot = sorted(read()[0] for _ in range(21))
            alternate = []
            switched = []
            writes = []
            for k in range(21):
                start = perf_counter()
                write(n + k, 1)
                writes.append((perf_counter() - start) * 1000)
                alternate.append(read()[0])
                read("b")
                switched.append(read()[0])
            _, last = read()
        store.pair_index = None
        if not first or last != read()[1]:
            raise ConfigError("双字影子结果不一致")
        return {
            "chunks": n,
            "indexed": int(indexed),
            "bytes": size,
            "chunks_per_sec": rate,
            "cold": cold,
            "p50": median(hot),
            "p95": hot[19],
            "after_write": median(alternate),
            "after_write_p95": sorted(alternate)[19],
            "write_p95": sorted(writes)[19],
            "switch_p95": sorted(switched)[19],
            "switch": median(switched),
        }
    finally:
        store.close()


if __name__ == "__main__":
    with TemporaryDirectory() as folder:
        for size in (1000, 10000, 100000):
            for enabled in (False, True):
                row = measure(Path(folder) / f"{size}-{enabled}.sqlite", size, enabled)
                sys.stdout.write(json.dumps(row) + "\n")
                sys.stdout.flush()
