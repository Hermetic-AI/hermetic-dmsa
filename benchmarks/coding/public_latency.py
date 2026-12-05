"""Measure matched p95 costs over 100 short Add/Search requests in each implementation."""

from __future__ import annotations

import json
import os
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any


def measure(root: Path, policy: dict[str, Any]) -> dict[str, float]:
    """Run the same profile in isolation from the other version's Python imports."""
    result = subprocess.run(
        [sys.executable, str(Path(__file__).resolve())],
        cwd=root,
        env={**os.environ, "PYTHONPATH": str(root / "src")},
        input=json.dumps(policy),
        encoding="utf8",
        capture_output=True,
        check=True,
    )
    return json.loads(result.stdout)


def worker() -> None:
    """Measure ordinary synchronous calls including SQLite commit, excluding interpreter startup."""
    from dmsa.memory import CodingMemory, SearchPolicy, SourceMessage

    policy = SearchPolicy(**json.load(sys.stdin))
    with tempfile.TemporaryDirectory() as tmp:
        memory = CodingMemory(Path(tmp) / "latency.db", policy=policy)
        adds = []
        searches = []
        try:
            for i in range(105):
                name = f"cache_{i}"
                fence = chr(96) * 3
                msgs = [
                    SourceMessage("user", f"{name} returns stale value"),
                    SourceMessage(
                        "assistant", f"{fence}py path={name}.py\nreturn item_{i}\n{fence}"
                    ),
                    SourceMessage("tool", f"test_{name}.py::test_value PASSED"),
                ]
                start = time.perf_counter_ns()
                memory.add(str(i), "cost", "session-" + str(i), msgs)
                mid = time.perf_counter_ns()
                memory.search(f"{name} stale value bug", "cost", 6)
                end = time.perf_counter_ns()
                if i >= 5:
                    adds.append((mid - start) / 1e6)
                    searches.append((end - mid) / 1e6)
        finally:
            memory.close()
        print(
            json.dumps(
                {
                    k: statistics.quantiles(group, n=100, method="inclusive")[94]
                    for k, group in (("add_p95_ms", adds), ("search_p95_ms", searches))
                }
            )
        )


if __name__ == "__main__":
    worker()
