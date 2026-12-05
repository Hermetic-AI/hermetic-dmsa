"""比较同一真实首稿的普通、历史断言和实际回归反馈。"""

import argparse
import ast
import json
import tempfile
from pathlib import Path

from benchmarks.coding.edit_application import apply_edits, json_complete
from benchmarks.coding.old_test_guard import OldTestGuard
from benchmarks.coding.public_cases import checkout, git, independent_tests
from benchmarks.coding.public_judge import judge
from benchmarks.coding.public_replay import codec, digest
from benchmarks.coding.public_solver import _generate, excerpts, package_files, version
from benchmarks.coding.sequence_retry_trials import MODEL_HASH, retry_prompts
from benchmarks.coding.source_read_trials import write
from benchmarks.coding.statement_edits import StatementEdits
from dmsa.errors import DMSAError
from dmsa.memory import CodingMemoryValidationError


def run(lab: Path, output: Path) -> None:
    """冻结同一首稿、源码、历史、反馈和预算，独立执行目标与旧测试。"""
    results = Path("benchmarks/results")
    original = json.loads((results / "cattrs-statement-regression.json").read_bytes())
    previous = json.loads((results / "cattrs-statements.plan.json").read_bytes())
    prior_results = json.loads((results / "cattrs-statements.json").read_bytes())
    prior_row = next(
        x
        for x in prior_results["rows"]
        if x["task"] == original["task"] and x["noise"] == original["noise"]
    )
    starter_path = lab / "statement-answers" / (prior_row["candidate"]["prompt_hash"] + ".json")
    starter = json.loads(starter_path.read_bytes())
    if (
        prior_results["plan"] != digest(previous)
        or starter["response"] != original["answer"]
        or starter["eval_count"] != prior_row["candidate"]["output_tokens"]
    ):
        raise DMSAError("starter or frozen plan changed")
    item = next(
        x
        for x in previous["inputs"]
        if x["case"]["task"] == original["task"] and x["noise"] == original["noise"]
    )
    case = item["case"]
    repo = lab / "sources" / case["repo"]
    model = version()
    if model != previous["model"] or model != MODEL_HASH:
        raise DMSAError("model changed")
    with tempfile.TemporaryDirectory() as td:
        root = Path(td).resolve()
        checkout(repo, case["revision"], root)
        guard = OldTestGuard(repo, case["revision"], root, item["old_nodes"])
        sources = excerpts(root, case["query"], case["repo"])
        editor = StatementEdits(package_files(root, case["repo"]), sources)
        status, _ = apply_edits(root, sources, editor.expand(original["answer"]))
        observed = guard(root)
        if status != "edited" or observed != original["feedback_after"]:
            raise DMSAError("starter regression changed")
    request = (
        editor.instruction
        + case["query"]
        + "\nSource files:\n"
        + json.dumps(sources, ensure_ascii=False)
        + "\nPrior memory:\n"
        + item["baseline"]["evidence"]
    )
    node = item["old_nodes"][0]
    path, _, name = node.partition("::")
    source = git(repo, "show", case["revision"] + ":" + path).decode("utf8")
    functions = [
        n for n in ast.parse(source).body if isinstance(n, ast.FunctionDef) and n.name == name
    ]
    if len(functions) != 1:
        raise DMSAError("historical test function not unique")
    example = ast.get_source_segment(source, functions[0])
    assertions = [
        ast.get_source_segment(source, n)
        for n in ast.walk(functions[0])
        if isinstance(n, ast.Assert)
    ]
    if not example or len(assertions) != 1 or not assertions[0]:
        raise DMSAError("historical assertion not uniquely grounded")
    generic = "The previous patch failed an old test. Return a corrected patch."
    historical = generic + "\nParent test example: " + node + "\n" + example
    detailed = historical + "\nObserved: " + observed
    prompts = retry_prompts(
        codec(),
        request,
        original["answer"],
        generic,
        historical,
        detailed,
        instruction=editor.instruction + "\n/no_think",
    )
    frozen = {
        "task": case,
        "old_nodes": item["old_nodes"],
        "model": model,
        "starter": digest(original["answer"]),
        "prompts": prompts,
        "first_output_tokens": prior_row["candidate"]["output_tokens"],
        "retry_limit": 256,
    }
    plan_path = output.with_suffix(".plan.json")
    if plan_path.exists() and json.loads(plan_path.read_bytes()) != frozen:
        raise DMSAError("trial plan changed")
    write(plan_path, frozen)
    rows = {}
    for arm, prompt in zip(("generic", "historical", "observed"), prompts, strict=True):
        key, answer = _generate(
            prompt, model, lab / "regression-three-answers", 256, schema=editor.schema
        )
        if answer["eval_count"] + frozen["first_output_tokens"] > 512:
            raise DMSAError("output budget exceeded")
        with tempfile.TemporaryDirectory() as td:
            root = Path(td).resolve()
            checkout(repo, case["revision"], root)
            try:
                expanded = editor.expand(answer["response"])
                status, error = apply_edits(root, sources, expanded)
            except CodingMemoryValidationError as exc:
                status, error = "invalid_edit", str(exc)
            old_exit, _ = independent_tests(repo, case["revision"], root, item["old_nodes"])
            target_exit, detail = judge(repo, case, root, status)
        if old_exit not in (0, 1) or target_exit not in (0, 1):
            raise DMSAError("judge unavailable: " + detail[-300:])
        rows[arm] = {
            "key": key,
            "response": answer["response"],
            "input_tokens": answer["prompt_eval_count"],
            "output_tokens": answer["eval_count"],
            "complete": json_complete(answer["response"]),
            "status": status,
            "error": error,
            "old_exit": old_exit,
            "target_exit": target_exit,
            "pass": status == "edited" and old_exit == 0 and target_exit == 0,
        }
    if len({row["input_tokens"] for row in rows.values()}) != 1:
        raise DMSAError("actual input tokens differ")
    write(output, {"plan": digest(frozen), "rows": rows})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("lab", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    run(args.lab.resolve(), args.output.resolve())
