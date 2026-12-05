"""在真实父子快照上建立不带历史的模型基线。"""

import json
import tempfile
from pathlib import Path

from benchmarks.coding.old_test_selection import choose_parent_tests
from benchmarks.coding.public_cases import checkout, independent_tests
from benchmarks.coding.public_judge import judge
from benchmarks.coding.public_replay import digest
from benchmarks.coding.public_solver import excerpts, solve, version
from benchmarks.coding.source_read_trials import write
from dmsa.errors import DMSAError

RESULTS = Path("benchmarks/results")


def run(lab: Path) -> None:
    """冻结父版题目和旧测试后，运行同一模型与 512 token 输出预算。"""
    source = json.loads((RESULTS / "keyword-holdout-snapshot-preflight-v2-deps.json").read_bytes())
    prior = {
        "inputs": [
            {
                k: x[k]
                for k in (
                    "case",
                    "original_parent",
                    "original_child",
                    "parent_sha256",
                    "child_sha256",
                    "synthetic_parent",
                    "synthetic_child",
                )
            }
            for x in source["rows"]
            if x["preflight"]["status"] == "ready"
        ]
    }
    model = version()
    expected_model = json.loads((RESULTS / "independent-cohort.plan.json").read_bytes())["model"]
    if model != expected_model:
        raise DMSAError("model or protocol changed")
    inputs = []
    for item in prior["inputs"]:
        case = item["case"]
        repo = lab / "snapshot-cases" / item["original_child"] / case["repo"]
        with tempfile.TemporaryDirectory() as td:
            root = Path(td).resolve()
            checkout(repo, case["revision"], root)
            nodes = choose_parent_tests(repo, case["revision"], root, case["query"])
            source_hash = digest(excerpts(root, case["query"], case["repo"]))
        inputs.append({**item, "old_nodes": nodes, "source_hash": source_hash})
    frozen = {
        "snapshot_plan": digest(prior),
        "model": model,
        "inputs": inputs,
        "memory": "unavailable; blank",
        "history_tokens": 0,
        "output_limit": 512,
    }
    plan_path = RESULTS / "snapshot-extra-baseline.plan.json"
    if plan_path.exists() and json.loads(plan_path.read_bytes()) != frozen:
        raise DMSAError("baseline plan changed")
    write(plan_path, frozen)
    path = RESULTS / "snapshot-extra-baseline.json"
    result = (
        json.loads(path.read_bytes()) if path.exists() else {"plan": digest(frozen), "rows": []}
    )
    if result["plan"] != digest(frozen):
        raise DMSAError("baseline results mismatch")
    done = {row["original_child"] for row in result["rows"]}
    for item in inputs:
        if item["original_child"] in done:
            continue
        case = item["case"]
        repo = lab / "snapshot-cases" / item["original_child"] / case["repo"]
        with tempfile.TemporaryDirectory() as td:
            root = Path(td).resolve()
            checkout(repo, case["revision"], root)
            if digest(excerpts(root, case["query"], case["repo"])) != item["source_hash"]:
                raise DMSAError("source window changed")
            answer = solve(
                root,
                case["query"],
                case["repo"],
                "",
                model,
                lab / "snapshot-extra-answers",
                first_limit=512,
            )
            old_exit = (
                independent_tests(repo, case["revision"], root, item["old_nodes"])[0]
                if item["old_nodes"]
                else None
            )
            target_exit, detail = judge(repo, case, root, answer["edit_status"])
        if target_exit not in (0, 1) or old_exit not in (None, 0, 1):
            raise DMSAError("judge unavailable: " + detail[-300:])
        result["rows"].append(
            {
                "original_child": item["original_child"],
                "kind": case["kind"],
                "query": case["query"],
                "old_nodes": item["old_nodes"],
                "answer": answer,
                "old_exit": old_exit,
                "target_exit": target_exit,
                "pass": (answer["edit_status"] == "edited" and old_exit == 0 and target_exit == 0),
            }
        )
        write(path, result)


if __name__ == "__main__":
    run(Path("../.experiments/goal-independent").resolve())
