"""固定历史、解题器和窗口，对照只读旧测试与沿旧测试读实现。"""

import argparse
import json
import re
import tempfile
from dataclasses import asdict
from pathlib import Path
from time import perf_counter

from benchmarks.coding.chain_http import _http
from benchmarks.coding.chain_read import targeted
from benchmarks.coding.chain_trials import _budget
from benchmarks.coding.history_judge import solve_and_judge
from benchmarks.coding.public_cases import checkout
from benchmarks.coding.public_localization import gold_spans
from benchmarks.coding.public_replay import BUDGET, codec, digest
from benchmarks.coding.public_solver import excerpts, version
from benchmarks.coding.source_read_trials import read_window, write
from benchmarks.coding.test_execution_read import traced_reads
from benchmarks.coding.test_history_trials import plan
from dmsa.errors import DMSAError
from dmsa.memory import SourceRead
from dmsa.observability.logging import get_logger

ARMS = ("historical_test", "test_and_execution")


def locations(reads):
    """报告只记文件、定义、首行和完整行数。"""
    return [[r.path, r.symbol, r.first, len(r.lines)] for r in reads if r]


def freeze(lab, items, previous, tok, pinned):
    """只用父版和可见历史确定两组输入，逐题核对上一轮模型收到的文字和窗口。"""
    prepared = []
    previous_rows = {
        r["task"]: r for r in previous["rows"] if r["arm"] == ARMS[0] and not r["repeat"]
    }
    for item in items:
        case = item["case"]
        repo = lab / "sources" / case["repo"]
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp).resolve()
            root = directory / "src-tree"
            checkout(repo, case["revision"], root)
            raw, _, _ = _http(item["history"], case, 2, directory)
            evidence = _budget(tok, raw)
            base, trace = targeted(root, repo.name, case["query"], evidence, 2, tok)
            if trace.get("test") != "delivered":
                base, _ = targeted(root, repo.name, case["query"], "", 0, tok)
            old = previous_rows[case["task"]]
            if old["evidence_hash"] != digest(evidence) or old["read"] != locations(base):
                raise DMSAError("baseline differs from frozen history trial")
            if pinned is None:
                start = perf_counter()
                new, audit = traced_reads(root, repo.name, case["query"], evidence, base, tok)
                elapsed_ms = round((perf_counter() - start) * 1000)
            else:
                saved = pinned[case["task"]]
                audit, elapsed_ms = saved["trace"], None
                new = [
                    SourceRead(**{**r, "lines": tuple(r["lines"])}) if r else None
                    for r in saved["windows"][ARMS[1]]
                ]
            arms = dict(zip(ARMS, (base, new), strict=True))
            for reads in arms.values():
                read_window(tok, "\n".join(r.text for r in reads if r))
            prepared.append((item, evidence, arms, audit, elapsed_ms))
    return prepared


def visibility(lab, prepared):
    """两组已完成解题判分后，再用上游补丁核对可编辑面新覆盖了哪些位置。"""
    results = []
    for item, _, arms, _, _ in prepared:
        case = item["case"]
        repo = lab / "sources" / case["repo"]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            checkout(repo, case["revision"], root)
            initial = {
                p: set(map(int, re.findall(r"^(\d+)\|", t, re.M)))
                for p, t in excerpts(root, case["query"], repo.name).items()
            }
        spans = gold_spans(repo, case)
        rows = []
        for path, span in spans:
            seen = bool(initial.get(path, set()).intersection(span))
            row = {"path": path, "first": span.start, "last": span.stop - 1, "initial": seen}
            for arm, reads in arms.items():
                row[arm] = seen or any(
                    r.path == path and r.first < span.stop and span.start < r.first + len(r.lines)
                    for r in reads
                    if r is not None
                )
            rows.append(row)
        results.append({"repo": repo.name, "task": case["task"], "hunks": rows})
    return results


def run(lab, scratch, output, previous_file, first_limit=256, read_plan=None):
    """先冻结源码读点，随后交叉执行两轮，只在两个独立判分条件均满足时计通过。"""
    previous = json.loads(previous_file.read_bytes())
    frozen = lab / "plans" / (previous["plan_sha256"] + ".json")
    items = json.loads(frozen.read_bytes()) if frozen.is_file() else plan(lab)
    model, tok = version(), codec()
    if digest(items) != previous["plan_sha256"] or model != previous["model"]:
        raise DMSAError("task manifest or model differs from previous trial")
    pinned = None
    if read_plan is not None:
        if not re.fullmatch(r"[0-9a-f]{64}", read_plan):
            raise DMSAError("invalid frozen read plan identifier")
        path = scratch / "plans" / (read_plan + ".json")
        if not path.is_file():
            raise DMSAError("frozen read plan missing")
        saved = json.loads(path.read_bytes())
        if digest(saved) != read_plan:
            raise DMSAError("frozen read plan changed")
        pinned = {r["task"]: r for r in saved}
        if set(pinned) != {item["case"]["task"] for item in items}:
            raise DMSAError("read plan has different tasks")
    prepared = freeze(lab, items, previous, tok, pinned)
    plans = [
        {
            "task": item["case"]["task"],
            "revision": item["case"]["revision"],
            "evidence": digest(ev),
            "trace": audit,
            "windows": {
                arm: [asdict(r) if r else None for r in reads] for arm, reads in arms.items()
            },
        }
        for item, ev, arms, audit, _ in prepared
    ]
    fingerprint = digest(plans)
    if read_plan is None:
        write(scratch / "plans" / (fingerprint + ".json"), plans)
    elif fingerprint != read_plan:
        raise DMSAError("source, baseline or evidence differs from pinned run")
    rows = []
    for item, evidence, arms, _, _ in prepared:
        case = item["case"]
        repo = lab / "sources" / case["repo"]
        for repeat in range(2):
            for arm in ARMS if not repeat else reversed(ARMS):
                reads = arms[arm]
                result = solve_and_judge(
                    repo,
                    item,
                    evidence,
                    model,
                    scratch / "answers" / str(repeat) / arm,
                    reads,
                    tok,
                    first_limit=first_limit,
                )
                rows.append(
                    {
                        "task": case["task"],
                        "repo": repo.name,
                        "repeat": repeat,
                        "arm": arm,
                        "evidence_hash": digest(evidence),
                        "read": locations(reads),
                        "window_hash": digest(
                            read_window(tok, "\n".join(r.text for r in reads if r))
                        ),
                        "test_nodes": case["nodes"],
                        "guard_nodes": item["guards"],
                        **result,
                    }
                )
        get_logger(__name__).info(
            "paired execution completed", repo=repo.name, task=case["task"][:7]
        )
    source_visibility = visibility(lab, prepared)
    pairs = {(r["task"], r["repeat"], r["arm"]): r["passed"] for r in rows}
    changes = [
        (pairs[t, repeat, ARMS[0]], pairs[t, repeat, ARMS[1]])
        for t, repeat, arm in pairs
        if arm == ARMS[0]
    ]
    write(
        output,
        {
            "model": model,
            "prior_plan_sha256": digest(items),
            "read_plan_sha256": fingerprint,
            "budgets": {
                "source": BUDGET,
                "memory": BUDGET,
                "output": 512,
                "first_limit": first_limit,
            },
            "traces": [
                {
                    "task": item["case"]["task"],
                    "query": item["case"]["query"],
                    "revision": item["case"]["revision"],
                    "probe_and_route_ms": ms,
                    **audit,
                }
                for item, _, _, audit, ms in prepared
            ],
            "posthoc_source_visibility": source_visibility,
            "rows": rows,
            "pairs": {
                "total": len(changes),
                "rescued": changes.count((False, True)),
                "harmed": changes.count((True, False)),
                "unchanged": sum(a == b for a, b in changes),
            },
        },
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("lab", type=Path)
    parser.add_argument("scratch", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--first-limit", choices=(256, 512), type=int, default=256)
    parser.add_argument("--read-plan", help="沿用首轮报告的 read_plan_sha256")
    parser.add_argument(
        "--previous",
        type=Path,
        default=Path(__file__).parents[1] / "results/public-test-history-transfer.json",
    )
    args = parser.parse_args()
    run(
        args.lab.resolve(),
        args.scratch.resolve(),
        args.output.resolve(),
        args.previous,
        args.first_limit,
        args.read_plan,
    )
