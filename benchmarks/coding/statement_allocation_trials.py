"""固定历史和总输出预算，对比行编辑与语句编辑。"""

import argparse
import json
import tempfile
from pathlib import Path

from benchmarks.coding.public_cases import checkout, independent_tests
from benchmarks.coding.public_judge import judge
from benchmarks.coding.public_replay import digest
from benchmarks.coding.public_solver import solve, version
from benchmarks.coding.source_read_trials import write
from dmsa.errors import DMSAError


def run(lab: Path, output: Path) -> None:
    """重用既有首稿对照，先冻结语句编辑格式再逐题执行。"""
    plan = json.loads((lab / "cattrs-plan.json").read_bytes())
    prior = json.loads(Path("benchmarks/results/cattrs-cohort.json").read_bytes())
    old = json.loads(Path("benchmarks/results/cattrs-old-tests.plan.json").read_bytes())
    if prior["plan"] != digest(plan) or old["cohort_plan"] != prior["plan"]:
        raise DMSAError("cohort mismatch")
    model = version()
    if model != plan["model"]:
        raise DMSAError("answer model changed")
    inputs = []
    for item in plan["items"]:
        case = item["case"]
        row = next(
            row
            for row in prior["rows"]
            if row["task"] == case["task"] and row["noise"] == item["noise"]
        )
        inputs.append(
            {
                "case": case,
                "noise": item["noise"],
                "history_hash": item["history_hash"],
                "baseline": row["arms"]["baseline"],
                "old_nodes": old["nodes"][case["task"]],
            }
        )
    frozen = {
        "cohort": prior["plan"],
        "model": model,
        "inputs": inputs,
        "allocation": [512],
        "edit_format": "shown_complete_statements",
        "max_output_tokens": 512,
    }
    plan_file = output.with_suffix(".plan.json")
    if plan_file.exists() and json.loads(plan_file.read_bytes()) != frozen:
        raise DMSAError("statement edit plan changed")
    write(plan_file, frozen)
    if output.exists():
        result = json.loads(output.read_bytes())
        if result["plan"] != digest(frozen):
            raise DMSAError("statement edit results belong to another plan")
    else:
        result = {"plan": digest(frozen), "rows": [], "complete": False}
    done = {(row["task"], row["noise"]) for row in result["rows"]}
    for item in inputs:
        case, baseline = item["case"], item["baseline"]
        if (case["task"], item["noise"]) in done:
            continue
        if not item["old_nodes"]:
            raise DMSAError("no validated old test nodes")
        repo = lab / "sources" / case["repo"]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            checkout(repo, case["revision"], root)
            answer = solve(
                root,
                case["query"],
                case["repo"],
                baseline["evidence"],
                model,
                lab / "statement-answers",
                first_limit=512,
                statement_edits=True,
            )
            old_exit, _ = independent_tests(repo, case["revision"], root, item["old_nodes"])
            test_exit, detail = judge(repo, case, root, answer["edit_status"])
        if test_exit not in (0, 1) or old_exit not in (0, 1):
            raise DMSAError("judge unavailable: " + detail[-300:])
        if answer["output_tokens"] > 512:
            raise DMSAError("model exceeded shared output limit")
        passed = answer["edit_status"] == "edited" and old_exit == 0 and test_exit == 0
        row = {
            "task": case["task"],
            "repo": case["repo"],
            "kind": case["kind"],
            "noise": item["noise"],
            "baseline_pass": baseline["pass"],
            "baseline_complete": baseline["final_complete"],
            "baseline_edit_status": baseline["edit_status"],
            "candidate": {**answer, "old_exit": old_exit, "test_exit": test_exit, "pass": passed},
            "delta": int(passed) - int(baseline["pass"]),
        }
        result["rows"].append(row)
        result["complete"] = len(result["rows"]) == len(inputs)
        write(output, result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("lab", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    run(args.lab.resolve(), args.output.resolve())
