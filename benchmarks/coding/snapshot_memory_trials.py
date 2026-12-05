"""以真实上游快照差异对照空历史、固定检索和 DMSA 判别。"""

import json
import tempfile
from pathlib import Path

from benchmarks.coding.chain_http import _http
from benchmarks.coding.chain_trials import _budget
from benchmarks.coding.public_cases import checkout, independent_tests
from benchmarks.coding.public_judge import judge
from benchmarks.coding.public_replay import codec, digest
from benchmarks.coding.public_solver import solve, version
from benchmarks.coding.source_read_trials import write
from dmsa.errors import DMSAError

RESULTS = Path("benchmarks/results")


def run(lab: Path) -> None:
    """先冻结真实祖先、输入窗口和检索结果，独立运行旧测试与目标测试。"""
    baseline = json.loads((RESULTS / "snapshot-blank-baseline.plan.json").read_bytes())
    history_plan = json.loads((RESULTS / "snapshot-history.plan.json").read_bytes())
    history = json.loads((RESULTS / "snapshot-history.json").read_bytes())
    if history["plan"] != digest(history_plan) or history_plan["baseline"] != digest(baseline):
        raise DMSAError("frozen history mismatch")
    model = version()
    if model != baseline["model"]:
        raise DMSAError("model changed")
    plan_path = RESULTS / "snapshot-memory-trials.plan.json"
    if plan_path.exists():
        saved = json.loads(plan_path.read_bytes())
        if (
            saved["model"] != model
            or saved["baseline"] != digest(baseline)
            or saved["history"] != digest(history)
        ):
            raise DMSAError("stored plan mismatch")
        evaluate(lab, saved)
        return
    tok = codec()
    inputs = []
    for item in baseline["inputs"]:
        case = item["case"]
        h = next(x for x in history["histories"] if x["original_child"] == item["original_child"])
        relevant = [x for x in h["turns"] if x["proxy"] > 0]
        distractors = [x for x in h["turns"] if x["proxy"] == 0]
        if not relevant:
            continue
        for level in ("relevant", "noisy"):
            turns = sorted(
                relevant + (distractors if level == "noisy" else []), key=lambda x: -x["order"]
            )
            records = {"blank": {"evidence": _budget(tok, "")}}
            for arm, weight in (("fixed", 0.0), ("dmsa", 1.0)):
                trace = {}
                with tempfile.TemporaryDirectory() as td:
                    raw, add_ms, search_ms = _http(
                        turns, case, 0, Path(td), diagnostic=weight, observation=weight, trace=trace
                    )
                records[arm] = {
                    "evidence": _budget(tok, raw),
                    "raw": raw,
                    "trace": trace,
                    "add_ms": add_ms,
                    "search_ms": search_ms,
                }
            if any(len(tok.encode(r["evidence"]).ids) != 256 for r in records.values()):
                raise DMSAError("memory window mismatch")
            inputs.append(
                {
                    "item": item,
                    "level": level,
                    "history": turns,
                    "history_hash": digest(turns),
                    "arms": records,
                }
            )
    frozen = {
        "baseline": digest(baseline),
        "history": digest(history),
        "inputs": inputs,
        "model": model,
        "memory_tokens": 256,
        "output_limit": 512,
        "labels": "title overlap proxy; noise is unrelated, not targeted",
    }
    write(plan_path, frozen)
    evaluate(lab, frozen)


def evaluate(lab: Path, frozen: dict) -> None:
    """重用冻结证据，可在逐臂中断后继续而不重算检索。"""
    output = RESULTS / "snapshot-memory-trials.json"
    result = (
        json.loads(output.read_bytes()) if output.exists() else {"plan": digest(frozen), "rows": []}
    )
    if result["plan"] != digest(frozen):
        raise DMSAError("result plan mismatch")
    done = {(r["task"], r["level"], r["arm"]) for r in result["rows"]}
    for row in frozen["inputs"]:
        item, case = row["item"], row["item"]["case"]
        repo = lab / "snapshot-cases" / item["original_child"] / case["repo"]
        for arm, record in row["arms"].items():
            if (item["original_child"], row["level"], arm) in done:
                continue
            with tempfile.TemporaryDirectory() as td:
                root = Path(td).resolve()
                checkout(repo, case["revision"], root)
                answer = solve(
                    root,
                    case["query"],
                    case["repo"],
                    record["evidence"],
                    frozen["model"],
                    lab / "snapshot-memory-answers",
                    first_limit=512,
                )
                old_exit, _ = independent_tests(repo, case["revision"], root, item["old_nodes"])
                test_exit, detail = judge(repo, case, root, answer["edit_status"])
            if old_exit not in (0, 1) or test_exit not in (0, 1):
                raise DMSAError("judge unavailable: " + detail[-300:])
            result["rows"].append(
                {
                    "task": item["original_child"],
                    "kind": case["kind"],
                    "level": row["level"],
                    "arm": arm,
                    "answer": answer,
                    "old_exit": old_exit,
                    "target_exit": test_exit,
                    "pass": answer["edit_status"] == "edited" and old_exit == 0 and test_exit == 0,
                }
            )
            write(output, result)


if __name__ == "__main__":
    run(Path("../.experiments/goal-independent").resolve())
