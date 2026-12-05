"""验证从父版调用签名提出的候选，保留无候选回退与旧测试判分。"""

import json
import tempfile
from pathlib import Path

from benchmarks.coding.edit_application import apply_edits
from benchmarks.coding.keyword_candidate import keyword_candidates
from benchmarks.coding.public_cases import checkout, independent_tests
from benchmarks.coding.public_judge import judge
from benchmarks.coding.public_replay import digest
from benchmarks.coding.public_solver import excerpts, package_files
from benchmarks.coding.query_scope import query_scope
from benchmarks.coding.source_read_trials import write
from dmsa.errors import DMSAError


def run(lab: Path, output: Path) -> None:
    """不读取修复版本构造候选；候选只在完整显示的原行上替换。"""
    results = Path("benchmarks/results")
    previous = json.loads((results / "cattrs-statements.plan.json").read_bytes())
    original = json.loads((results / "cattrs-statements.json").read_bytes())
    if original["plan"] != digest(previous):
        raise DMSAError("baseline plan changed")
    inputs = []
    for item in previous["inputs"]:
        case = item["case"]
        repo = lab / "sources" / case["repo"]
        with tempfile.TemporaryDirectory() as td:
            root = Path(td).resolve()
            checkout(repo, case["revision"], root)
            files = package_files(root, case["repo"])
            scope = query_scope(case["query"], files)
            candidates = keyword_candidates(files, *scope) if scope else []
            sources = excerpts(root, case["query"], case["repo"])
        baseline = next(
            row["candidate"]
            for row in original["rows"]
            if row["task"] == case["task"] and row["noise"] == item["noise"]
        )
        inputs.append(
            {**item, "candidates": candidates, "sources": sources, "statement_baseline": baseline}
        )
    frozen = {
        "previous": digest(previous),
        "inputs": inputs,
        "method": "unique direct import and one deleted keyword segment",
    }
    plan_path = output.with_suffix(".plan.json")
    if plan_path.exists() and json.loads(plan_path.read_bytes()) != frozen:
        raise DMSAError("frozen plan changed")
    write(plan_path, frozen)
    rows = []
    for item in inputs:
        case = item["case"]
        baseline = item["statement_baseline"]
        candidates = item["candidates"]
        row = {
            "task": case["task"],
            "kind": case["kind"],
            "noise": item["noise"],
            "candidate_count": len(candidates),
            "baseline_pass": baseline["pass"],
        }
        if len(candidates) != 1:
            rows.append({**row, "status": "fallback", "pass": baseline["pass"], "delta": 0})
            continue
        candidate = candidates[0]
        repo = lab / "sources" / case["repo"]
        with tempfile.TemporaryDirectory() as td:
            root = Path(td).resolve()
            checkout(repo, case["revision"], root)
            old_base, _ = independent_tests(repo, case["revision"], root, item["old_nodes"])
            path, line = candidate["path"], candidate["line"]
            source_line = (root / path).read_text("utf8").splitlines()[line - 1]
            prefix = source_line.encode("utf8")[: candidate["column"]].decode("utf8")
            remainder = source_line[len(prefix) :]
            if not remainder.startswith(candidate["old"] + "="):
                raise DMSAError("candidate no longer matches source")
            replacement = prefix + candidate["new"] + remainder[len(candidate["old"]) :]
            edits = json.dumps(
                {"edits": [{"file": path, "first": line, "last": line, "replacement": replacement}]}
            )
            status, error = apply_edits(root, item["sources"], edits)
            old_exit, _ = independent_tests(repo, case["revision"], root, item["old_nodes"])
            target_exit, detail = judge(repo, case, root, status)
        if old_base != 0 or old_exit not in (0, 1) or target_exit not in (0, 1):
            raise DMSAError("test unavailable: " + detail[-300:])
        passed = status == "edited" and old_exit == 0 and target_exit == 0
        rows.append(
            {
                **row,
                "status": status,
                "error": error,
                "old_base": old_base,
                "old_exit": old_exit,
                "target_exit": target_exit,
                "pass": passed,
                "delta": int(passed) - int(baseline["pass"]),
            }
        )
    write(output, {"plan": digest(frozen), "rows": rows})


if __name__ == "__main__":
    run(
        Path("../.experiments/goal-independent").resolve(),
        Path("benchmarks/results/cattrs-keyword-candidate.json").resolve(),
    )
