"""在已观察仓库记录候选触发率，不把它作为独立确认。"""

import json
import tempfile
from pathlib import Path
from time import perf_counter

from benchmarks.coding.keyword_candidate import keyword_candidates
from benchmarks.coding.public_cases import checkout
from benchmarks.coding.public_replay import digest
from benchmarks.coding.public_solver import package_files
from benchmarks.coding.query_scope import query_scope
from benchmarks.coding.source_read_trials import write


def run(lab: Path, output: Path) -> None:
    """按现成冻结题表扫描，不读取修复版或测试答案。"""
    previous = json.loads(Path("benchmarks/results/independent-cohort.plan.json").read_bytes())
    rows = []
    for item in previous["items"]:
        case = item["case"]
        with tempfile.TemporaryDirectory() as td:
            root = Path(td).resolve()
            checkout(lab / "sources" / case["repo"], case["revision"], root)
            start = perf_counter()
            files = package_files(root, case["repo"])
            scope = query_scope(case["query"], files)
            candidates = keyword_candidates(files, *scope) if scope else []
            milliseconds = (perf_counter() - start) * 1000
        rows.append(
            {
                "repo": case["repo"],
                "task": case["task"],
                "kind": case["kind"],
                "noise": item["noise"],
                "scope": scope,
                "candidates": candidates,
                "scan_ms": milliseconds,
            }
        )
    write(
        output,
        {
            "cohort": digest(previous),
            "status": "previously observed exploratory audit",
            "rows": rows,
        },
    )


if __name__ == "__main__":
    run(
        Path("../.experiments/goal-independent").resolve(),
        Path("benchmarks/results/keyword-legacy-audit.json").resolve(),
    )
