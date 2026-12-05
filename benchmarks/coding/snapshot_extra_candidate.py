"""对冻结的新仓无历史基线检查候选触发，不用目标测试选候选。"""

import hashlib
import json
import tempfile
from pathlib import Path

from benchmarks.coding.keyword_candidate import keyword_candidates
from benchmarks.coding.public_cases import checkout
from benchmarks.coding.public_replay import digest
from benchmarks.coding.public_solver import package_files
from benchmarks.coding.query_scope import query_scope
from benchmarks.coding.source_read_trials import write
from dmsa.errors import DMSAError


def run(lab: Path) -> None:
    """本批仅在候选为零时复用原答案，不把未运行的候选标成通过。"""
    results = Path("benchmarks/results")
    protocol = json.loads((results / "keyword-holdout-protocol.json").read_bytes())
    for name, expected in protocol["source_sha256"].items():
        if hashlib.sha256(Path(name).read_bytes()).hexdigest() != expected:
            raise DMSAError("candidate policy changed")
    plan = json.loads((results / "snapshot-extra-baseline.plan.json").read_bytes())
    baseline = json.loads((results / "snapshot-extra-baseline.json").read_bytes())
    if baseline["plan"] != digest(plan):
        raise DMSAError("baseline plan mismatch")
    rows = []
    for item in plan["inputs"]:
        case = item["case"]
        repo = lab / "snapshot-cases" / item["original_child"] / case["repo"]
        with tempfile.TemporaryDirectory() as td:
            root = Path(td).resolve()
            checkout(repo, case["revision"], root)
            files = package_files(root, case["repo"])
            scope = query_scope(case["query"], files)
            candidates = keyword_candidates(files, *scope) if scope else []
        previous = next(
            x for x in baseline["rows"] if x["original_child"] == item["original_child"]
        )
        rows.append(
            {
                "original_child": item["original_child"],
                "repo": case["repo"],
                "query": case["query"],
                "kind": case["kind"],
                "scope": scope,
                "candidates": candidates,
                "baseline_pass": previous["pass"],
                "candidate_pass": previous["pass"] if not candidates else None,
                "delta": 0 if not candidates else None,
                "status": "fallback" if not candidates else "candidate_not_judged",
            }
        )
    write(
        results / "snapshot-extra-candidate.json",
        {
            "plan": digest(plan),
            "rows": rows,
            "limitation": "blank history only; no relevant/noisy comparison",
        },
    )


if __name__ == "__main__":
    run(Path("../.experiments/goal-independent").resolve())
