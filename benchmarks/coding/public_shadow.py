"""在策略验收完成后，逐道留出 Bug 独立重放完整 DMSA。"""

from __future__ import annotations

import argparse
import json
import tempfile
from collections import defaultdict
from pathlib import Path

from benchmarks.coding.public_cases import COMMITS, checkout
from benchmarks.coding.public_history import history, isolated
from benchmarks.coding.public_history_checks import enrich
from benchmarks.coding.public_judge import judge
from benchmarks.coding.public_replay import BUDGET, POLICIES, codec, digest, window
from benchmarks.coding.public_report import direction
from benchmarks.coding.public_solver import solve, version
from dmsa.memory.coding.extraction import line_verdict
from dmsa.memory.kernel.observations import parse_observations
from dmsa.memory.kernel.selector import CHECK


def raw_opportunities(turns: list[dict]) -> dict[str, int]:
    """数出检索前已存在的观察。每条历史补丁各自重放的检查按修改前后区分。"""
    checks: dict[tuple[str, str], dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    conditions = 0
    for turn in turns:
        phase = "before"
        for message in turn["messages"]:
            if message["role"] == "assistant":
                phase = "after"
                continue
            lines = message["content"].splitlines()
            conditions += sum(bool(parse_observations(line)) for line in lines)
            if lines and message["role"] == "tool":
                tests = CHECK.findall(lines[0])
                state = line_verdict(lines[0])
                if len(tests) == 1 and state:
                    checks[phase, tests[0]][state].add(turn["request_id"])
    opposite = sum(
        any(a != b for a in states["FAILED"] for b in states["PASSED"])
        for states in checks.values()
    )
    return {"raw_condition_lines": conditions, "raw_opposite_named_checks": opposite}


def run(lab: Path) -> None:
    """保持写入、分词、编辑范围一致，只替换读取策略，在新副本执行上游测试。"""
    decision = json.loads((lab / "paired-report.json").read_text("utf8"))
    if decision.get("holdout_pairs") != 64:
        raise ValueError("complete the frozen holdout comparison first")
    sealed = json.loads((lab / "candidate-source.json").read_text("utf8"))
    writer = Path(sealed["checkout"])
    final_file = lab / "final-reader.json"
    final = json.loads(final_file.read_text("utf8")) if final_file.exists() else sealed
    reader = Path(final["checkout"])
    frozen = json.loads((lab / "candidate.json").read_text("utf8"))
    if version() != frozen["model"] or sealed["source_sha256"] != frozen["source"]:
        raise ValueError("model or candidate no longer matches the frozen comparison")
    tokenizer = codec()
    save = lab / "shadow-bugs.json"
    rows = []
    for repo, (bugs, _) in COMMITS.items():
        for ref in bugs.split():
            case = json.loads((lab / "cases" / (repo + "-" + ref + ".json")).read_text("utf8"))
            if case["split"] != "holdout":
                continue
            src = lab / "sources" / repo
            rel, noise = history(src, case["revision"], case["query"])
            for level in ("relevant", "noisy"):
                base = lab / "paired-v2" / "holdout" / repo / case["task"] / level
                turns = sorted(rel + (noise if level == "noisy" else []), key=lambda t: -t["order"])
                turns = [enrich(src, t, lab / "historical-tests" / repo) for t in turns]
                with tempfile.TemporaryDirectory() as tmp:
                    db = Path(tmp) / "memory.db"
                    isolated(writer, "write", db, {"history": turns})
                    readings = {}
                    for name in ("fixed", "slots"):
                        policy = {**POLICIES[name], "max_tokens": BUDGET}
                        found = isolated(
                            reader, "read", db, {"policy": policy, "query": case["query"]}
                        )
                        evidence = window(tokenizer, found["text"])
                        cached = base / (name + ".json")
                        if cached.exists():
                            row = json.loads(cached.read_text("utf8"))
                            if (
                                row.get("status") != "ok"
                                or row["model"] != frozen["model"]
                                or row["candidate_snapshot"] != frozen["source"]
                                or row["history_hash"] != digest(turns)
                                or row["evidence"] != evidence
                                or row["test_nodes"] != case["nodes"]
                            ):
                                raise ValueError(f"original evidence or judge differs for {base}")
                        else:
                            with tempfile.TemporaryDirectory() as trial:
                                dest = Path(trial)
                                checkout(src, case["revision"], dest)
                                row = solve(
                                    dest,
                                    case["query"],
                                    repo,
                                    evidence,
                                    frozen["model"],
                                    lab / "cache",
                                )
                                code, _ = judge(src, case, dest, row["edit_status"])
                            if code not in (0, 1):
                                raise RuntimeError(
                                    f"upstream tests could not judge {repo} {ref} {level}"
                                )
                            row["test_exit"] = code
                        readings[name] = {
                            **row,
                            "diagnostic": found["diagnostic"],
                            "evidence": evidence,
                        }
                fixed, slots = readings["fixed"], readings["slots"]
                rows.append(
                    {
                        "repo": repo,
                        "task": ref,
                        "noise": level,
                        "history_hash": digest(turns),
                        "reader_source": final["source_sha256"],
                        **raw_opportunities(turns),
                        "fixed_prompt": fixed["prompt_hash"],
                        "slots_prompt": slots["prompt_hash"],
                        "fixed_tokens": fixed["input_tokens"],
                        "slots_tokens": slots["input_tokens"],
                        **slots["diagnostic"],
                        "note_delivered": any(
                            tag in slots["evidence"] for tag in ("[observed ", "[same check=")
                        ),
                        "prefix_changed": fixed["evidence"] != slots["evidence"],
                        "fixed_exit": fixed["test_exit"],
                        "slots_exit": slots["test_exit"],
                        "result": direction(fixed["test_exit"], slots["test_exit"]),
                    }
                )
    tmp = save.with_suffix(".tmp")
    tmp.write_text(json.dumps(rows, indent=2), encoding="utf8")
    tmp.replace(save)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("lab", type=Path)
    run(parser.parse_args().lab.resolve())
