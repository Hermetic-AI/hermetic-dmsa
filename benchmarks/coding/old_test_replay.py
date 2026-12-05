"""在历史候选补丁上补验按题面选择的父版本测试。"""

import argparse
import json
import tempfile
from pathlib import Path

from benchmarks.coding.edit_application import apply_edits
from benchmarks.coding.old_test_selection import choose_parent_tests
from benchmarks.coding.public_cases import checkout, independent_tests
from benchmarks.coding.public_replay import digest
from benchmarks.coding.public_solver import excerpts
from benchmarks.coding.source_read_trials import write
from dmsa.errors import DMSAError


def run(lab: Path, report: Path, plan_path: Path, output: Path) -> None:
    """先冻结每道题的旧测试，再重放两组原始回答。"""
    plan = json.loads(plan_path.read_bytes())
    prior = json.loads(report.read_bytes())
    if prior["plan"] != digest(plan) or not prior["complete"]:
        raise DMSAError("cohort or frozen plan differs")
    selections = {}
    for item in plan["items"]:
        case = item["case"]
        if case["task"] in selections:
            continue
        repo = lab / "sources" / case["repo"]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            checkout(repo, case["revision"], root)
            selections[case["task"]] = choose_parent_tests(
                repo, case["revision"], root, case["query"]
            )
    selection_path = output.with_suffix(".plan.json")
    frozen = {"cohort_plan": prior["plan"], "nodes": selections}
    if selection_path.exists() and json.loads(selection_path.read_bytes()) != frozen:
        raise DMSAError("old test selection changed")
    write(selection_path, frozen)
    rows = []
    for row in prior["rows"]:
        case = next(i["case"] for i in plan["items"] if i["case"]["task"] == row["task"])
        nodes = selections[case["task"]]
        repo = lab / "sources" / case["repo"]
        record = {"task": case["task"], "noise": row["noise"], "nodes": nodes, "arms": {}}
        for arm, previous in row["arms"].items():
            answer = json.loads(
                (lab / "answers" / (previous["prompt_hash"] + ".json")).read_bytes()
            )
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp).resolve()
                checkout(repo, case["revision"], root)
                sources = excerpts(root, case["query"], case["repo"])
                status, _ = apply_edits(root, sources, answer["response"])
                if status != previous["edit_status"]:
                    raise DMSAError("frozen answer did not reproduce")
                results = {}
                if nodes:
                    code, detail = independent_tests(
                        repo, case["revision"], root, nodes, case_outcomes=results
                    )
                    if code not in (0, 1):
                        raise DMSAError("old test replay unavailable: " + detail[-400:])
                record["arms"][arm] = {"edit_status": status, "old_cases": results}
        rows.append(record)
    write(output, {"source_report": digest(prior), "selection": digest(frozen), "rows": rows})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("lab", "report", "plan", "output"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    run(*(path.resolve() for path in vars(args).values()))
