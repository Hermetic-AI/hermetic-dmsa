"""复用第十轮冻结的模型输入，对无检查、行为检查、分支解释与局部修补逐题判分。"""

import argparse
import json
from pathlib import Path
from time import perf_counter

from benchmarks.coding.behavior_check import BehaviorCheck
from benchmarks.coding.behavior_history import check_outcome
from benchmarks.coding.operation_edit_trials import RESULTS
from benchmarks.coding.public_replay import codec, digest
from benchmarks.coding.public_solver import version
from benchmarks.coding.source_read_trials import write
from benchmarks.coding.test_history_trials import solve_and_judge
from dmsa.errors import DMSAError
from dmsa.memory import SourceRead


def run(lab: Path, prior: Path, output: Path) -> None:
    """所有实验组沿用相同首稿缓存、源码、证据窗口和历史预期。"""
    previous = json.loads((RESULTS / "public-behavior-factorial.json").read_bytes())
    r6 = json.loads((RESULTS / "public-test-history-transfer.json").read_bytes())
    plan = json.loads((prior / "plans" / (previous["plan"] + ".json")).read_bytes())
    tasks = json.loads((lab / "plans" / (r6["plan_sha256"] + ".json")).read_bytes())
    model, tok = version(), codec()
    if (
        model != previous["model"]
        or digest(plan) != previous["plan"]
        or digest(tasks) != r6["plan_sha256"]
    ):
        raise DMSAError("frozen model or input data changed")
    arms = ("unchecked", "off", "explain", "repair")
    rows = []
    for item, spec in zip(tasks, plan, strict=True):
        case = item["case"]
        if spec["task"] != case["task"] or spec["revision"] != case["revision"]:
            raise DMSAError("frozen task mismatch")
        evidence = spec["evidence"]["combined"]
        reads = [
            SourceRead(**{**r, "lines": tuple(r["lines"])}) if r else None for r in spec["reads"]
        ]
        for repeat in range(2):
            prev = next(
                r
                for r in previous["rows"]
                if r["arm"] == "combined" and r["task"] == case["task"] and r["repeat"] == repeat
            )
            for arm in arms if not repeat else reversed(arms):
                gate = None
                if spec["expected"] and arm != "unchecked":
                    gate = BehaviorCheck(
                        lambda root, exp=spec["expected"]: check_outcome(root, exp), branch_mode=arm
                    )
                start = perf_counter()
                answer = solve_and_judge(
                    lab / "sources" / case["repo"],
                    item,
                    evidence,
                    model,
                    prior / "answers" / str(repeat),
                    reads,
                    tok,
                    scoped=True,
                    audit=True,
                    behavior=gate,
                )
                if (
                    answer["prompt_hashes"][0] != prev["prompt_hashes"][0]
                    or digest(evidence) != prev["evidence_hash"]
                    or digest(spec["reads"]) != prev["read_hash"]
                ):
                    raise DMSAError("first draft inputs diverged")
                rows.append(
                    {
                        "arm": arm,
                        "repo": case["repo"],
                        "task": case["task"],
                        "repeat": repeat,
                        "elapsed_s": round(perf_counter() - start, 3),
                        "tests": case["nodes"],
                        "guards": item["guards"],
                        "evidence_hash": digest(evidence),
                        **answer,
                    }
                )
    write(
        output,
        {
            "model": model,
            "prior_plan": previous["plan"],
            "memory_tokens": 256,
            "source_tokens": 256,
            "output_limits": [256, 256],
            "rows": rows,
        },
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("lab", "prior", "output"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    run(args.lab.resolve(), args.prior.resolve(), args.output.resolve())
