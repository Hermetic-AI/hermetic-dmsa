"""诊断 cycle2 里判别器 24 次触发各自卡在哪一道门。

只读: 重新生成与当时完全相同的历史(用 history_hash 校验), 用冻结快照重建写入库,
再用冻结快照的读取端逐门复现。不调用任何模型, 不改任何已有结果文件。
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any

from benchmarks.coding.public_history import history, isolated
from benchmarks.coding.public_history_checks import enrich
from benchmarks.coding.public_replay import BUDGET, POLICIES, digest

TRACE = Path(__file__).with_name("diagnostic_trace.py")


def traced(root: Path, db: Path, payload: dict[str, Any]) -> dict[str, Any]:
    """在指定快照的 dmsa 上运行只读追踪, 与 public_history.isolated 同构。"""
    env = {**os.environ, "PYTHONPATH": str(root / "src"), "PYTHONUTF8": "1"}
    run = subprocess.run(
        [sys.executable, str(TRACE)],
        input=json.dumps({**payload, "db": str(db)}),
        capture_output=True,
        encoding="utf8",
        cwd=root,
        env=env,
    )
    if run.returncode:
        raise RuntimeError(run.stderr[-2000:])
    return json.loads(run.stdout)


def index_rows(lab: Path) -> dict[tuple[str, str, str, str], dict[str, Any]]:
    """按 (split, repo, task, noise+arm) 索引当时的逐臂落盘记录。"""
    index: dict[tuple[str, str, str, str], dict[str, Any]] = {}
    for file in (lab / "paired-v2").rglob("*.json"):
        row = json.loads(file.read_text("utf8"))
        key = (row["split"], row["repo"], row["task"][:7], row["noise"] + "/" + row["arm"])
        index[key] = row
    return index


def rebuild_turns(lab: Path, case: dict[str, Any], level: str) -> list[dict[str, Any]]:
    """按 public_replay.run_case 的完全相同顺序重建写入历史。"""
    repo = lab / "sources" / case["repo"]
    rel, noise = history(repo, case["revision"], case["query"])
    cache = lab / "historical-tests" / case["repo"]
    rel = [enrich(repo, turn, cache) for turn in rel]
    noise = [enrich(repo, turn, cache) for turn in noise]
    return sorted(rel + (noise if level == "noisy" else []), key=lambda r: -r["order"])


def main() -> None:
    """对每个触发用例给出首个卡点, 并汇总分布。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lab", type=Path, required=True)
    parser.add_argument("--results", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--reader",
        type=Path,
        default=None,
        help="读取端 src 的上级目录; 默认用当时的 candidate 快照, 可换成当前工作树做对照",
    )
    parser.add_argument(
        "--writer",
        type=Path,
        default=None,
        help="写入端 src 的上级目录; 默认用当时的 candidate 快照, 可换成当前工作树做对照",
    )
    args = parser.parse_args()
    lab = args.lab.resolve()
    results = json.loads(args.results.read_text("utf8"))
    rows = index_rows(lab)
    candidate = json.loads((lab / "candidate-source.json").read_text("utf8"))
    root = Path(candidate["checkout"])
    reader = args.reader.resolve() if args.reader else root
    writer = args.writer.resolve() if args.writer else root
    triggered = [c for c in results["cases"] if c["diagnostic"]["triggered"]]
    groups: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
    for case in triggered:
        groups.setdefault((case["repo"], case["task"], case["noise"]), []).append(case)
    cases_out: list[dict[str, Any]] = []
    fidelity: list[dict[str, Any]] = []
    for (repo_name, task, level), members in sorted(groups.items()):
        case = json.loads((lab / "cases" / f"{repo_name}-{task}.json").read_text("utf8"))
        turns = rebuild_turns(lab, case, level)
        rebuilt = digest(turns)
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "new.db"
            isolated(writer, "write", db, {"history": turns, "reference": ""})
            for member in members:
                arm = member["arm"]
                recorded = rows[(member["split"], repo_name, task, level + "/" + arm)]
                trace = traced(
                    reader,
                    db,
                    {
                        "policy": {**POLICIES[arm], "max_tokens": BUDGET},
                        "query": case["query"],
                    },
                )
                selector = trace["selector"] or {}
                conditions = trace["conditions"]
                recorded_ids = list(recorded.get("returned_ids") or [])
                rebuilt_ids = list(trace.get("hit_ids") or [])
                cases_out.append(
                    {
                        "repo": repo_name,
                        "task": task,
                        "split": member["split"],
                        "noise": level,
                        "kind": member["kind"],
                        "arm": arm,
                        "policy": POLICIES[arm],
                        "recorded_triggered": member["diagnostic"]["triggered"],
                        "recorded_notes": member["diagnostic"]["notes"],
                        "recorded_selector_visible": member["selector_visible"],
                        "recorded_returned_ids": recorded_ids,
                        "rebuilt_returned_ids": rebuilt_ids,
                        "returned_ids_identical": recorded_ids == rebuilt_ids,
                        "returned_ids_overlap": len(set(recorded_ids) & set(rebuilt_ids)),
                        "selector": selector,
                        "conditions": conditions,
                        "selector_first_failed_gate": selector.get("first_failed_gate"),
                        "conditions_first_failed_gate": (
                            conditions.get("first_failed_gate") if conditions else "not_called"
                        ),
                    }
                )
                fidelity.append(
                    {
                        "repo": repo_name,
                        "task": task,
                        "noise": level,
                        "arm": arm,
                        "rebuilt_history_hash": rebuilt,
                        "recorded_history_hash": recorded["history_hash"],
                        "match": rebuilt == recorded["history_hash"],
                    }
                )
    output = {
        "source_results": str(args.results),
        "lab": str(lab),
        "reader_snapshot": candidate["source_sha256"],
        "reader_root": str(reader),
        "writer_root": str(writer),
        "n_triggered_cases": len(triggered),
        "n_distinct_configurations": len(groups),
        "fidelity_note": (
            "history_hash 逐字节一致只可能发生在重建代码与当时运行代码相同的情况下;"
            "本次 5/8 配置不一致, 因此额外用 recorded_returned_ids 与重建命中做块级比对。"
        ),
        "history_fidelity": fidelity,
        "n_history_hash_match": sum(1 for f in fidelity if f["match"]),
        "n_returned_ids_identical": sum(1 for c in cases_out if c["returned_ids_identical"]),
        "selector_gate_distribution": dict(
            Counter(c["selector_first_failed_gate"] for c in cases_out)
        ),
        "conditions_gate_distribution": dict(
            Counter(c["conditions_first_failed_gate"] for c in cases_out)
        ),
        "cases": cases_out,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf8")
    print(json.dumps(output["selector_gate_distribution"], ensure_ascii=False))
    print(json.dumps(output["conditions_gate_distribution"], ensure_ascii=False))
    print("fidelity all match:", all(f["match"] for f in fidelity))


if __name__ == "__main__":
    main()
