"""在固定代码版本间交叉替换写入和检索，测实际前缀与热态 P95。"""

from __future__ import annotations

import argparse
import json
import math
import os
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path
from typing import Any

BASE = "b286a20"
QUERY = "fix stale price in src/cache.py when two tenants reuse an id"
HISTORY = [
    ("user", "src/cache.py serves stale prices"),
    ("assistant", "Maybe because TTL expired in src/cache.py"),
    ("assistant", "Root cause: tenant missing from the cache key"),
    (
        "assistant",
        "--- a/src/cache.py\n+++ b/src/cache.py\n@@ -1 +1 @@\n-key = id\n+key = tenant, id",
    ),
    ("tool", "tests/test_cache.py::test_tenant PASSED"),
]


def _worker(phase: str, database: str) -> dict[str, Any]:
    from dmsa.memory import CodingMemory, SourceMessage, estimate_tokens

    mem = CodingMemory(database)
    if phase == "write":
        for i, (role, body) in enumerate(HISTORY):
            mem.add(str(i), "u", "s", [SourceMessage(role, body)])
        for i in range(12):
            mem.add(
                f"n{i}",
                "u",
                f"noise{i}",
                [SourceMessage("assistant", f"cache TTL note for theme {i}")],
            )
        # Mark the writer's outputs as sealed in this disposable fixture only:
        # opening them with the new reader must not silently change the writer arm.
        mem.store.db.executemany(
            "INSERT OR IGNORE INTO metadata VALUES(?,'1')",
            [("field_provenance_v2",), ("field_provenance_v3",)],
        )
        mem.store.db.commit()
        result = {}
    elif phase == "read":
        hits = mem.search(QUERY, "u", 100)
        # All answer-side arms see the same maximum prefix, in the same order.
        body = "\n".join(h.content for h in hits)
        low, high = 0, len(body)
        while low < high:
            mid = (low + high + 1) // 2
            if estimate_tokens(body[:mid]) <= 256:
                low = mid
            else:
                high = mid - 1
        prefix = body[:low]
        result = {
            "answer_prefix": prefix,
            "answer_prefix_tokens": estimate_tokens(prefix),
            "ids": [h.id for h in hits],
            "evidence": [h.content for h in hits],
            "tokens": sum(estimate_tokens(h.content) for h in hits),
            "verified_card_in_prefix": any(
                "[episode]" in h.content and "test_tenant PASSED" in h.content for h in hits[:3]
            ),
            "resolved": None,
        }
    else:
        writes, searches = [], []
        for run in range(22):
            scope = f"u{run}"
            messages = [SourceMessage("user", f"session event {i} cache check") for i in range(100)]
            start = time.perf_counter()
            mem.add("batch", scope, "s", messages)
            write = (time.perf_counter() - start) * 1000
            start = time.perf_counter()
            mem.search(QUERY, scope, 100)
            if run:
                writes.append(write)
                searches.append((time.perf_counter() - start) * 1000)

        def p95(values: list[float]) -> float:
            return round(sorted(values)[math.ceil(0.95 * len(values)) - 1], 3)

        result = {
            "samples": len(writes),
            "add_100_p95_ms": p95(writes),
            "search_p95_ms": p95(searches),
        }
    mem.close()
    return result


def measure() -> dict[str, Any]:
    """同源固定历史、K=100、单 CPU 进程；测量不调用模型。"""
    root = Path(__file__).resolve().parents[2]
    with tempfile.TemporaryDirectory() as directory:
        tmp = Path(directory)
        archive = tmp / "base.zip"
        subprocess.run(
            ["git", "archive", "--format=zip", "-o", str(archive), BASE, "src", "benchmarks"],
            cwd=root,
            check=True,
        )
        with zipfile.ZipFile(archive) as zipped:
            zipped.extractall(tmp / "base")
        sources = {"baseline": tmp / "base" / "src", "candidate": root / "src"}

        def run(version: str, phase: str, db: Path) -> dict[str, Any]:
            output = subprocess.check_output(
                [sys.executable, str(Path(__file__).resolve()), "--worker", phase, str(db)],
                env={
                    **os.environ,
                    "PYTHONPATH": str(sources[version]),
                    "PYTHONIOENCODING": "utf-8",
                },
                cwd=tmp,
            )
            return json.loads(output)

        arms = {}
        for writer in sources:
            db = tmp / f"{writer}.db"
            run(writer, "write", db)
            for reader in sources:
                arms[f"{writer}_write_{reader}_read"] = run(reader, "read", db)
        timings = {v: run(v, "perf", tmp / f"perf-{v}.db") for v in sources}
        smoke = {}
        for name, source in sources.items():
            for history in ("analogy", "none"):
                path = tmp / f"{name}-{history}.json"
                subprocess.run(
                    [
                        sys.executable,
                        "-m",
                        "benchmarks.coding.selftest",
                        "--arms",
                        "tuned",
                        "--levels",
                        "relevant_only",
                        "L2",
                        "--history",
                        history,
                        "--seed",
                        "17",
                        "--out",
                        str(path),
                    ],
                    cwd=source.parent,
                    env={
                        **os.environ,
                        "PYTHONPATH": str(source),
                        "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
                    },
                    check=True,
                )
                report = json.loads(path.read_text(encoding="utf8"))
                smoke[f"{name}_{history}"] = report["summary"]["tuned"]["overall"]
        return {
            "synthetic_selftest": smoke,
            "baseline_commit": BASE,
            "fixture": "synthetic diagnostic; sparse CPU; one warm-up",
            "query": QUERY,
            "no_memory": {"evidence": [], "tokens": 0, "resolved": None},
            "arms": arms,
            "timings": timings,
        }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--worker", nargs=2, help=argparse.SUPPRESS)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    data = _worker(*args.worker) if args.worker else measure()
    payload = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.write_text(payload, encoding="utf8")
    else:
        sys.stdout.write(payload)
