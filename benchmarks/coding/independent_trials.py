"""在冻结的新仓库题目上比较普通检索与适用性过滤。"""

import argparse
import json
import tempfile
from dataclasses import asdict
from pathlib import Path

from benchmarks.coding.chain_http import _http
from benchmarks.coding.chain_trials import _budget
from benchmarks.coding.frozen_ablation import parents
from benchmarks.coding.public_cases import checkout, git, independent_tests
from benchmarks.coding.public_judge import judge
from benchmarks.coding.public_replay import codec, digest
from benchmarks.coding.public_solver import solve, version
from benchmarks.coding.source_read_trials import write
from dmsa.errors import DMSAError
from dmsa.gradient.policy import RetrievalPolicy
from dmsa.gradient.release import evaluate


def run(lab: Path, output: Path, *, plan_name: str = "independent-plan.json") -> None:
    """固定两组输入预算，逐题保存原测试及新测试的结果。"""
    plan = json.loads((lab / plan_name).read_bytes())
    model = version()
    if model != plan["model"]:
        raise DMSAError("model differs from frozen cohort")
    tok = codec()
    plan_hash = digest(plan)
    if output.exists():
        result = json.loads(output.read_bytes())
        if result["plan"] != plan_hash:
            raise DMSAError("output belongs to a different plan")
    else:
        result = {"plan": plan_hash, "rows": [], "complete": False}
    completed = {(r["task"], r["noise"]) for r in result["rows"]}
    for item in plan["items"]:
        case = item["case"]
        if (case["task"], item["noise"]) in completed:
            continue
        turns = item["history"]
        if digest(turns) != item["history_hash"]:
            raise DMSAError("history has changed")
        repo = lab / "sources" / case["repo"]
        row = {key: case[key] for key in ("repo", "task", "revision", "kind", "split")}
        row.update(
            noise=item["noise"],
            history_hash=item["history_hash"],
            oracle=item["reference_status"],
            arms={},
        )
        for arm, setting in (("baseline", 0), ("dmsa", 1)):
            with tempfile.TemporaryDirectory() as tmp:
                raw, add_ms, search_ms = _http(turns, case, 0, Path(tmp), applicability=setting)
            evidence = _budget(tok, raw)
            if len(tok.encode(evidence).ids) != plan["memory_token_budget"]:
                raise DMSAError("evidence budget mismatch")
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp).resolve()
                checkout(repo, case["revision"], root)
                guards = parents(repo, case, root)
                answer = solve(
                    root,
                    case["query"],
                    case["repo"],
                    evidence,
                    model,
                    lab / "answers",
                    first_limit=plan["output_token_budget"],
                )
                old, _ = (
                    independent_tests(repo, case["revision"], root, guards)
                    if guards
                    else (None, "")
                )
                code, detail = judge(repo, case, root, answer["edit_status"])
            if code not in (0, 1) or old not in (0, 1, None):
                raise DMSAError("independent judge unavailable: " + detail[-500:])
            row["arms"][arm] = {
                **answer,
                "test_exit": code,
                "old_exit": old,
                "old_nodes": guards,
                "pass": code == 0 and old in (0, None),
                "evidence_hash": digest(evidence),
                "evidence": evidence,
                "memory_tokens": len(tok.encode(evidence).ids),
                "add_ms": add_ms,
                "search_ms": search_ms,
            }
        row["delta"] = int(row["arms"]["dmsa"]["pass"]) - int(row["arms"]["baseline"]["pass"])
        result["rows"].append(row)
        result["complete"] = len(result["rows"]) == len(plan["items"])
        write(output, result)
    gate_rows = []
    summary = {}
    for row in result["rows"]:
        base, proposed = row["arms"]["baseline"], row["arms"]["dmsa"]
        label = row["kind"] + "/" + row["noise"]
        cell = summary.setdefault(label, {"paired": 0, "rescued": 0, "harmed": 0, "unchanged": 0})
        cell["paired"] += 1
        cell[{1: "rescued", -1: "harmed", 0: "unchanged"}[row["delta"]]] += 1
        case = next(item["case"] for item in plan["items"] if item["case"]["task"] == row["task"])
        repo = lab / "sources" / row["repo"]
        test_hash = digest(
            [
                git(repo, "show", case["task"] + ":" + path).decode("utf8")
                for path in sorted({node.partition("::")[0] for node in case["nodes"]})
            ]
        )
        gate_rows.append(
            {
                **{
                    key: row[key]
                    for key in (
                        "repo",
                        "task",
                        "revision",
                        "kind",
                        "noise",
                        "split",
                        "history_hash",
                    )
                },
                "seed": 42,
                "model": model,
                "test_hash": test_hash,
                "policy": "dmsa",
                "baseline_exit": int(not base["pass"]),
                "candidate_exit": int(not proposed["pass"]),
                "baseline_tokens": base["memory_tokens"],
                "candidate_tokens": proposed["memory_tokens"],
                "add_delta_ms": proposed["add_ms"] - base["add_ms"],
                "search_delta_ms": proposed["search_ms"] - base["search_ms"],
            }
        )
    result["summary"] = summary
    result["gate_rows"] = gate_rows
    result["release"] = evaluate(
        {
            "policies": {"dmsa": asdict(RetrievalPolicy().changed(applicability=1).search)},
            "rows": gate_rows,
        }
    )
    write(output, result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("lab", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--plan", default="independent-plan.json")
    args = parser.parse_args()
    run(args.lab.resolve(), args.output.resolve(), plan_name=args.plan)
