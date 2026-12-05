"""固定 Search 来源，比较原窗口和多来源差异窗口。"""

import argparse
import json
import tempfile
from pathlib import Path

from benchmarks.coding.chain_http import _http
from benchmarks.coding.compact_history import compact_history
from benchmarks.coding.public_cases import checkout, independent_tests
from benchmarks.coding.public_judge import judge
from benchmarks.coding.public_replay import codec, digest
from benchmarks.coding.public_solver import solve, version
from benchmarks.coding.source_read_trials import read_window, write
from dmsa.errors import DMSAError


def run(lab: Path, output: Path) -> None:
    """在全部新输入冻结后，对固定答案模型运行独立测试。"""
    plan = json.loads((lab / "cattrs-plan.json").read_bytes())
    prior = json.loads(Path("benchmarks/results/cattrs-cohort.json").read_bytes())
    old = json.loads(Path("benchmarks/results/cattrs-old-tests.plan.json").read_bytes())
    if prior["plan"] != digest(plan) or old["cohort_plan"] != prior["plan"]:
        raise DMSAError("frozen cohort mismatch")
    model, tok = version(), codec()
    if model != plan["model"]:
        raise DMSAError("answer model changed")
    inputs = []
    for item in plan["items"]:
        case = item["case"]
        row = next(
            r for r in prior["rows"] if r["task"] == case["task"] and r["noise"] == item["noise"]
        )
        with tempfile.TemporaryDirectory() as tmp:
            raw, _, _ = _http(item["history"], case, 0, Path(tmp), applicability=0)
        brief = compact_history(raw, tok)
        if not brief:
            brief = ""
        inputs.append(
            {
                "case": case,
                "noise": item["noise"],
                "history_hash": item["history_hash"],
                "baseline": row["arms"]["baseline"]["evidence"],
                "compact": read_window(tok, brief),
                "old_nodes": old["nodes"][case["task"]],
                "baseline_prompt": row["arms"]["baseline"]["prompt_hash"],
            }
        )
    frozen = {"cohort": prior["plan"], "model": model, "inputs": inputs, "limit": 512}
    plan_file = output.with_suffix(".plan.json")
    if plan_file.exists() and json.loads(plan_file.read_bytes()) != frozen:
        raise DMSAError("compact trial inputs changed")
    write(plan_file, frozen)
    result = {"plan": digest(frozen), "rows": [], "complete": False}
    for item in inputs:
        case = item["case"]
        repo = lab / "sources" / case["repo"]
        row = {key: case[key] for key in ("repo", "task", "revision", "kind", "split")}
        row.update(noise=item["noise"], arms={})
        for arm in ("baseline", "compact"):
            evidence = item[arm]
            if len(tok.encode(evidence).ids) != 256:
                raise DMSAError("different context budgets")
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp).resolve()
                checkout(repo, case["revision"], root)
                answer = solve(
                    root,
                    case["query"],
                    case["repo"],
                    evidence,
                    model,
                    lab / "answers",
                    first_limit=512,
                )
                if arm == "baseline" and answer["prompt_hash"] != item["baseline_prompt"]:
                    raise DMSAError("baseline prompt differs")
                old_exit, _ = independent_tests(repo, case["revision"], root, item["old_nodes"])
                code, detail = judge(repo, case, root, answer["edit_status"])
            if code not in (0, 1) or old_exit not in (0, 1):
                raise DMSAError("judge unavailable: " + detail[-350:])
            row["arms"][arm] = {
                **answer,
                "evidence": evidence,
                "old_exit": old_exit,
                "test_exit": code,
                "pass": answer["edit_status"] == "edited" and old_exit == 0 and code == 0,
            }
        row["delta"] = int(row["arms"]["compact"]["pass"]) - int(row["arms"]["baseline"]["pass"])
        result["rows"].append(row)
        result["complete"] = len(result["rows"]) == len(inputs)
        write(output, result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("lab", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    run(args.lab.resolve(), args.output.resolve())
