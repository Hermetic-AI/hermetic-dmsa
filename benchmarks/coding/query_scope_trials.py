"""对比全局语句菜单与查询明确函数的局部语句菜单。"""

import argparse
import json
import tempfile
from pathlib import Path

from benchmarks.coding.edit_application import apply_edits, json_complete
from benchmarks.coding.public_cases import checkout, independent_tests
from benchmarks.coding.public_judge import judge
from benchmarks.coding.public_replay import digest
from benchmarks.coding.public_solver import _generate, excerpts, package_files, solve, version
from benchmarks.coding.query_scope import query_scope
from benchmarks.coding.source_read_trials import write
from benchmarks.coding.statement_edits import StatementEdits
from dmsa.errors import DMSAError
from dmsa.memory import CodingMemoryValidationError


def scoped_solve(root, case, evidence, model, cache):
    """只对唯一具名函数约束可修改语句；无法确认时复用全局模式。"""
    files = package_files(root, case["repo"])
    scope = query_scope(case["query"], files)
    sources = excerpts(root, case["query"], case["repo"])
    menu = StatementEdits(files, sources)
    choices = {
        key: value
        for key, value in menu.choices.items()
        if scope and value[0].path == scope[0] and value[0].symbol == scope[1]
    }
    if not choices:
        answer = solve(
            root,
            case["query"],
            case["repo"],
            evidence,
            model,
            cache,
            first_limit=512,
            statement_edits=True,
        )
        return {**answer, "scope": None}
    menu.choices = choices
    prompt = (
        menu.instruction
        + "Edit only "
        + scope[0]
        + "::"
        + scope[1]
        + ".\n"
        + case["query"]
        + "\nSource files:\n"
        + json.dumps(sources, ensure_ascii=False)
        + "\nPrior memory (quoted observations):\n"
        + evidence
        + "\n/no_think"
    )
    key, raw = _generate(prompt, model, cache, 512, schema=menu.schema)
    try:
        status, error = apply_edits(root, sources, menu.expand(raw["response"]))
    except CodingMemoryValidationError as exc:
        status, error = "invalid_edit", str(exc)
    return {
        "scope": list(scope),
        "first_complete": json_complete(raw["response"]),
        "final_complete": json_complete(raw["response"]),
        "prompt_hash": key,
        "input_tokens": raw["prompt_eval_count"],
        "output_tokens": raw["eval_count"],
        "edit_status": status,
        "final_error": error,
    }


def run(lab: Path, output: Path) -> None:
    """重用既有首稿对照，先冻结语句编辑格式再逐题执行。"""
    plan = json.loads((lab / "cattrs-plan.json").read_bytes())
    prior = json.loads(Path("benchmarks/results/cattrs-cohort.json").read_bytes())
    statement_plan = json.loads(Path("benchmarks/results/cattrs-statements.plan.json").read_bytes())
    statement_results = json.loads(Path("benchmarks/results/cattrs-statements.json").read_bytes())
    old = json.loads(Path("benchmarks/results/cattrs-old-tests.plan.json").read_bytes())
    if (
        prior["plan"] != digest(plan)
        or old["cohort_plan"] != prior["plan"]
        or statement_results["plan"] != digest(statement_plan)
    ):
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
                "statement_baseline": next(
                    r["candidate"]
                    for r in statement_results["rows"]
                    if r["task"] == case["task"] and r["noise"] == item["noise"]
                ),
                "old_nodes": old["nodes"][case["task"]],
            }
        )
    frozen = {
        "cohort": prior["plan"],
        "model": model,
        "inputs": inputs,
        "allocation": [512],
        "edit_format": "query_scoped_statements",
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
            answer = scoped_solve(
                root, case, baseline["evidence"], model, lab / "statement-answers"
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
            "baseline_pass": item["statement_baseline"]["pass"],
            "baseline_complete": item["statement_baseline"]["final_complete"],
            "baseline_edit_status": item["statement_baseline"]["edit_status"],
            "candidate": {**answer, "old_exit": old_exit, "test_exit": test_exit, "pass": passed},
            "delta": int(passed) - int(item["statement_baseline"]["pass"]),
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
