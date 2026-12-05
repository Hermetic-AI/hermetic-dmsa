"""在独立公开快照上核对冻结候选器的触发范围。"""

import hashlib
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
from dmsa.errors import DMSAError


def run(lab: Path) -> None:
    """只扫描通过预检的父版；基线与历史缺席时不计算净增。"""
    results = Path("benchmarks/results")
    protocol = json.loads((results / "keyword-holdout-protocol.json").read_bytes())
    for path, expected in protocol["source_sha256"].items():
        if hashlib.sha256(Path(path).read_bytes()).hexdigest() != expected:
            raise DMSAError("frozen policy changed: " + path)
    preflight = json.loads((results / "keyword-holdout-snapshot-preflight-deps.json").read_bytes())
    inputs = [
        {
            key: x[key]
            for key in (
                "case",
                "original_parent",
                "original_child",
                "parent_sha256",
                "child_sha256",
                "synthetic_parent",
                "synthetic_child",
            )
        }
        for x in preflight["rows"]
        if x["preflight"]["status"] == "ready"
    ]
    plan = {
        "protocol": digest(protocol),
        "inputs": inputs,
        "limits": "snapshot-only: no historical evidence or model baseline",
    }
    plan_path = results / "keyword-holdout-snapshot-audit.plan.json"
    if plan_path.exists() and json.loads(plan_path.read_bytes()) != plan:
        raise DMSAError("audit plan changed")
    write(plan_path, plan)
    rows = []
    for item in inputs:
        case = item["case"]
        repo = lab / "snapshot-cases" / item["original_child"] / case["repo"]
        with tempfile.TemporaryDirectory() as td:
            root = Path(td).resolve()
            checkout(repo, case["revision"], root)
            started = perf_counter()
            files = package_files(root, case["repo"])
            scope = query_scope(case["query"], files)
            candidates = keyword_candidates(files, *scope) if scope else []
            elapsed = (perf_counter() - started) * 1000
        rows.append(
            {
                "original_child": item["original_child"],
                "kind": case["kind"],
                "query": case["query"],
                "scope": scope,
                "candidates": candidates,
                "scan_ms": elapsed,
                "baseline": "not_run",
                "delta": None,
            }
        )
    write(results / "keyword-holdout-snapshot-audit.json", {"plan": digest(plan), "rows": rows})


if __name__ == "__main__":
    run(Path("../.experiments/goal-independent").resolve())
