"""按同一批祖先和真实 HTTP 查询分别核对原始、进入 Add 和交付的跨文件线索。"""

import argparse
import json
import re
import sqlite3
import tempfile
from collections import Counter
from contextlib import closing
from pathlib import Path, PurePosixPath

from benchmarks.coding.chain_trials import _budget, _http
from benchmarks.coding.public_cases import git
from benchmarks.coding.public_history import commit_diff
from benchmarks.coding.public_replay import codec
from benchmarks.coding.source_history import source_payload
from benchmarks.coding.source_read_trials import write
from dmsa.memory.adapters.source_witness import parse_witness
from dmsa.memory.kernel.history_chain import _locations, source_locations


def edges(locations):
    """只统计两端均有定义的跨文件关系。"""
    return {
        (entry, target)
        for entry, targets in locations.items()
        for target in targets
        if target in locations
    }


def stage_audit(labs, *, with_source=False):
    """按祖先提交去重，按题目与噪声条件计数 HTTP 交付。"""
    tok = codec()
    changes = {}
    queries = []
    counts = Counter()
    stored = set()
    for lab in labs:
        for frozen in sorted((lab / "history").glob("*.json")):
            case = json.loads((lab / "verified" / frozen.name).read_bytes())
            repo = lab / "sources" / case["repo"]
            if case["repo"] == "click":
                continue
            groups = [[], []]
            for group, turns in zip(groups, json.loads(frozen.read_bytes()), strict=True):
                for t in turns:
                    ref = t["request_id"]
                    key = (repo.name, ref)
                    if key not in changes:
                        raw, packed = commit_diff(repo, ref)
                        if not packed:
                            changes[key] = None
                        else:
                            receipts = []
                            if with_source:
                                packed, receipts = source_payload(repo, ref, raw)
                            paths = re.findall(r"^\+\+\+ b/([^\s]+)", raw, re.M)
                            added = re.findall(r"^\+\+\+ b/([^\s]+)", packed, re.M)
                            known = {}
                            if len(paths) > 1:
                                for name in paths:
                                    body = git(repo, "show", ref + ":" + name).decode(
                                        "utf8", "replace"
                                    )
                                    known.update(source_locations(PurePosixPath(name), body))
                            changes[key] = (
                                packed,
                                {
                                    "repo": repo.name,
                                    "commit": ref,
                                    "raw_files": paths,
                                    "add_files": added,
                                    "same_commit_source_edges": sorted(edges(known)),
                                    "raw_diff_edges": sorted(edges(_locations(raw))),
                                    "add_edges": sorted(
                                        edges(_locations(packed))
                                        | {
                                            (w.caller, w.target)
                                            for t in receipts
                                            if (w := parse_witness(t))
                                        }
                                    ),
                                    "patch_and_source_chars": len(packed) + sum(map(len, receipts)),
                                },
                                receipts,
                            )
                    item = changes[key]
                    if item and item[0]:
                        group.append(
                            {
                                **t,
                                "messages": [
                                    {**m, "content": item[0]} if m["role"] == "assistant" else m
                                    for m in t["messages"]
                                ]
                                + [{"role": "tool", "content": body} for body in item[2]],
                            }
                        )
            for noise in ("relevant", "noisy"):
                turns = sorted(
                    groups[0] + (groups[1] if noise == "noisy" else []), key=lambda t: -t["order"]
                )
                with tempfile.TemporaryDirectory() as tmp:
                    result, _, _ = _http(turns, case, 2, Path(tmp))
                    if with_source:
                        with closing(sqlite3.connect(Path(tmp) / "mem.db")) as conn:
                            for (body,) in conn.execute(
                                "SELECT text FROM chunks WHERE role='tool'"
                            ):
                                witness = parse_witness(body)
                                if witness:
                                    stored.add(
                                        (
                                            repo.name,
                                            witness.revision,
                                            witness.caller,
                                            witness.target,
                                        )
                                    )

                def pair(text):
                    head = text.partition("[request=")[0]
                    found = re.findall(
                        r"^(?:entry|implementation)=(\S+) @[a-f0-9]{64}$", head, re.M
                    )
                    return found if len(found) == 2 else []

                visible = _budget(tok, result)
                origin = re.search(
                    r"^static_source=([a-f0-9]+) call_line=(\d+) definition_line=(\d+)$",
                    visible.partition("[request=")[0],
                    re.M,
                )
                queries.append(
                    {
                        "repo": repo.name,
                        "task": case["task"],
                        "noise": noise,
                        "search_edge": pair(result),
                        "solver_edge": pair(visible),
                        "visible_static_source": origin.group(0) if origin else None,
                    }
                )
    commits = [value[1] for value in changes.values() if value]
    counts.update(
        {
            "frozen_commits": len(changes),
            "excluded_full_diff": len(changes) - len(commits),
            "search_queries": len(queries),
        }
    )
    for row in commits:
        for field in ("raw_files", "add_files"):
            counts["multi_" + field] += len(row[field]) > 1
        for field in ("same_commit_source_edges", "raw_diff_edges", "add_edges"):
            counts[field] += len(row[field])
    for row in queries:
        for field in ("search_edge", "solver_edge"):
            counts[field] += bool(row[field])
    counts["filtered_or_unpacked_files"] = sum(
        len(set(r["raw_files"]) - set(r["add_files"])) for r in commits
    )
    if with_source:
        counts["stored_source_edges"] = len(stored)
    return {"counts": dict(counts), "commits": commits, "queries": queries}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("labs", type=Path, nargs="+")
    parser.add_argument("--with-source", action="store_true")
    args = parser.parse_args()
    write(args.output, stage_audit(args.labs, with_source=args.with_source))
