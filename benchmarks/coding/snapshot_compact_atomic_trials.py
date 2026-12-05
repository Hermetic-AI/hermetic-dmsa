"""固定已返回来源，比较原窗口与压缩差异窗口。"""

import json
import tempfile
from pathlib import Path

from benchmarks.coding.compact_history import compact_history
from benchmarks.coding.public_cases import checkout, independent_tests
from benchmarks.coding.public_judge import judge
from benchmarks.coding.public_replay import codec, digest
from benchmarks.coding.public_solver import solve, version
from benchmarks.coding.source_read_trials import read_window, write
from dmsa.errors import DMSAError

RESULTS = Path("benchmarks/results")


def run(lab: Path) -> None:
    """先冻结窗口，复用原检索答案，只对新表达重新作答。"""
    prior = json.loads((RESULTS / "snapshot-memory-trials.plan.json").read_bytes())
    outcomes = json.loads((RESULTS / "snapshot-memory-trials.json").read_bytes())
    if outcomes["plan"] != digest(prior) or version() != prior["model"]:
        raise DMSAError("prior trial or model changed")
    tok = codec()
    inputs = []
    for item in prior["inputs"]:
        baseline = next(
            x
            for x in outcomes["rows"]
            if x["task"] == item["item"]["original_child"]
            and x["level"] == item["level"]
            and x["arm"] == "fixed"
        )
        compact = compact_history(item["arms"]["fixed"]["raw"], tok)
        inputs.append(
            {
                "item": item["item"],
                "level": item["level"],
                "baseline": baseline,
                "compact": read_window(tok, compact),
            }
        )
    plan = {
        "prior": digest(prior),
        "model": prior["model"],
        "inputs": inputs,
        "history_tokens": 256,
        "output_limit": 512,
    }
    plan_path = RESULTS / "snapshot-compact-atomic.plan.json"
    if plan_path.exists() and json.loads(plan_path.read_bytes()) != plan:
        raise DMSAError("frozen compact plan changed")
    write(plan_path, plan)
    output = RESULTS / "snapshot-compact-atomic.json"
    result = (
        json.loads(output.read_bytes()) if output.exists() else {"plan": digest(plan), "rows": []}
    )
    if result["plan"] != digest(plan):
        raise DMSAError("results differ from plan")
    done = {(r["task"], r["level"]) for r in result["rows"]}
    for row in inputs:
        item, case = row["item"], row["item"]["case"]
        if (item["original_child"], row["level"]) in done:
            continue
        repo = lab / "snapshot-cases" / item["original_child"] / case["repo"]
        with tempfile.TemporaryDirectory() as td:
            root = Path(td).resolve()
            checkout(repo, case["revision"], root)
            answer = solve(
                root,
                case["query"],
                case["repo"],
                row["compact"],
                prior["model"],
                lab / "snapshot-compact-answers",
                first_limit=512,
            )
            old, _ = independent_tests(repo, case["revision"], root, item["old_nodes"])
            target, detail = judge(repo, case, root, answer["edit_status"])
        if old not in (0, 1) or target not in (0, 1):
            raise DMSAError("judge unavailable: " + detail[-300:])
        passed = answer["edit_status"] == "edited" and old == 0 and target == 0
        result["rows"].append(
            {
                "task": item["original_child"],
                "level": row["level"],
                "baseline_pass": row["baseline"]["pass"],
                "answer": answer,
                "old_exit": old,
                "target_exit": target,
                "pass": passed,
                "delta": int(passed) - int(row["baseline"]["pass"]),
            }
        )
        write(output, result)


if __name__ == "__main__":
    run(Path("../.experiments/goal-independent").resolve())
