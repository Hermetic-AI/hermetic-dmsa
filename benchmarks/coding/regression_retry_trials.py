"""用固定可运行草稿比较普通、历史断言和实际回归反馈。"""

import argparse
import ast
import json
import tempfile
from pathlib import Path

from benchmarks.coding.edit_application import apply_edits
from benchmarks.coding.function_edit import statement_choices
from benchmarks.coding.preserve_exhaustion import exhaustion_replacement
from benchmarks.coding.public_cases import checkout, git, independent_tests
from benchmarks.coding.public_replay import codec, digest
from benchmarks.coding.public_solver import _generate, version
from benchmarks.coding.regression_feedback import regression_feedback
from benchmarks.coding.sequence_history import MODULE, prepare
from benchmarks.coding.sequence_judge import judge_answers
from benchmarks.coding.sequence_retry_trials import LIMIT, MODEL_HASH, draft, retry_prompts
from benchmarks.coding.source_read_trials import write
from dmsa.errors import DMSAError
from dmsa.memory import CodingMemoryValidationError

ARMS = ("generic", "historical_assertion", "observed_regression")
CONSTRAINED = "preserve_comparison"
RESULTS = Path(__file__).resolve().parents[1] / "results"


def prepare_trial(repo, previous):
    """重放旧补丁并确认旧测试确实由通过变失败，完成后才构造提示。"""
    report = json.loads((RESULTS / "public-preservation-retry.json").read_bytes())
    old = report["cases"]["accumulate"]
    plan = json.loads((previous / "plans" / (report["plan"] + ".json")).read_bytes())
    if digest(plan) != report["plan"] or plan["model"] != MODEL_HASH:
        raise DMSAError("previous evaluation plan has changed")
    task = plan["inputs"]["accumulate"]
    starter = old["rows"]["statement_evidence"]
    reply = json.loads(
        (
            previous.parent / "code-round14" / "answers" / (starter["prompt_hash"] + ".json")
        ).read_bytes()
    )
    if digest(reply["response"]) != starter["response_hash"]:
        raise DMSAError("frozen starter response has changed")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        revision = task["revision"]
        checkout(repo, revision, root)
        base, _ = independent_tests(repo, revision, root, [task["node"]])
        rec, observed, flags, quote, header = prepare(root, revision, task["query"], "accumulate")
        if base != 0 or (quote, header) != (task["quote"], task["header"]):
            raise DMSAError("parent evidence does not match the frozen task")
        code = (root / MODULE).read_text("utf8")
        fn = next(
            n
            for n in ast.parse(code).body
            if isinstance(n, ast.FunctionDef) and n.name == "accumulate"
        )
        shown = {int(row.partition("|")[0]) for row in task["sources"][MODULE].splitlines()}
        editor = statement_choices(MODULE, "accumulate", fn, code.splitlines(), shown)
        if editor is None:
            raise DMSAError("frozen edit surface is unavailable")
        expanded = editor.expand(reply["response"])
        edits = json.loads(expanded)["edits"]
        if edits != starter["proposed_patch"] or len(edits) != 1:
            raise DMSAError("starter did not reproduce the frozen diff")
        status, _ = apply_edits(root, task["sources"], expanded)
        failed, trace = independent_tests(repo, revision, root, [rec.node], trace=True)
        test_path = rec.node.partition("::")[0]
        witness = regression_feedback(
            rec.node, git(repo, "show", revision + ":" + test_path).decode("utf8"), trace
        )
        if status != "edited" or failed != 1 or not witness:
            raise DMSAError("no grounded old-test regression: " + trace[-2000:])
    edit = edits[0]
    return (
        task,
        (rec, observed, flags),
        editor,
        starter["prompt_hash"],
        {**reply, "expanded": expanded},
        {
            **witness,
            "previous_line": f"{edit['file']}:{edit['first']}",
            "before": code.splitlines()[edit["first"] - 1].strip(),
            "after": edit["replacement"].strip(),
        },
    )


def run(repo, previous, lab, output):
    """固定首稿、语句菜单和总预算，然后用没有送给模型的目标测试判分。"""
    model = version()
    if model != MODEL_HASH:
        raise DMSAError("unexpected local model")
    task, case, editor, key, starter, witness = prepare_trial(repo, previous)
    base_feedback = (
        "The draft did not pass validation. Fix the requested behavior and preserve old behavior."
    )
    evidence = "\n".join(
        x
        for x in task["header"].splitlines()
        if x.startswith(("parent_failure_example=", "parent_control_example="))
    )
    historical = f"{base_feedback}\n{evidence}\nKeep passing: {task['preserve']}"
    actual = (
        f"{base_feedback}\n{evidence}\n"
        "The old test passed on the parent and failed on this draft.\n"
        f"{witness['node']} line {witness['line']}: {witness['assertion']}\n"
        f"Observed on draft: {witness['observed']}\n"
        f"Changed line {witness['previous_line']}\nParent: {witness['before']}\n"
        f"Draft: {witness['after']}"
    )
    tok = codec()
    prompts = retry_prompts(
        tok,
        "Request: " + task["prompt"].partition("\nRequest: ")[2],
        starter["response"],
        base_feedback,
        historical,
        actual,
        instruction=editor.instruction,
    )
    record, parent, _ = case
    probe = parent[record.failing]
    replacement = (
        exhaustion_replacement(witness["before"])
        if record.failing.endswith(".empty.drain.output")
        and probe["expected"] == []
        and probe["actual"] == "RuntimeError"
        else None
    )
    constrained = (
        json.dumps(
            {"line": int(witness["previous_line"].rpartition(":")[2]), "replacement": replacement}
        )
        if replacement
        else ""
    )
    frozen = {
        "previous_plan": digest(task),
        "starter": digest(starter["response"]),
        "model": model,
        "witness": witness,
        "prompts": dict(zip(ARMS, prompts, strict=True)),
        "retry_limit": LIMIT,
        "constrained": constrained,
    }
    plan_hash = digest(frozen)
    write(lab / "plans" / (plan_hash + ".json"), frozen)
    turns = {"first": (key, starter)}
    observations = {}
    for arm, prompt in zip(ARMS, prompts, strict=True):
        answer, raw = _generate(prompt, model, lab / "answers", LIMIT, schema=editor.schema)
        try:
            expanded = editor.expand(raw["response"])
        except CodingMemoryValidationError as exc:
            expanded = ""
            observations[arm] = {"application": "invalid_edit", "error": str(exc)}
        turns[arm] = (answer, {**raw, "expanded": expanded})
    if len({turns[a][1]["prompt_eval_count"] for a in ARMS}) != 1:
        raise DMSAError("retry lengths differ")
    if constrained:
        turns[CONSTRAINED] = (
            digest(constrained),
            {
                "response": constrained,
                "expanded": editor.expand(constrained),
                "prompt_eval_count": 0,
                "eval_count": 0,
            },
        )
    for arm, (_, raw) in turns.items():
        if raw["expanded"]:
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp).resolve()
                checkout(repo, task["revision"], root)
                observations[arm] = draft(repo, root, task["sources"], raw["expanded"], case)
    passed = judge_answers(
        repo,
        {"accumulate": task},
        {"accumulate": case},
        {"accumulate": turns},
        {"accumulate": observations},
        (*ARMS, CONSTRAINED) if constrained else ARMS,
    )
    if constrained:
        row = passed["accumulate"]["rows"][CONSTRAINED]
        row.update(extra_call=False, generated_by="ast", local_candidates=1)
    write(
        output,
        {
            "plan": plan_hash,
            "starter_prompt_hash": key,
            "model": model,
            "witness": witness,
            "retry_limit": LIMIT,
            "cases": passed,
        },
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("repo", "previous", "lab", "output"):
        parser.add_argument(key, type=Path)
    run(*(p.resolve() for p in vars(parser.parse_args()).values()))
