"""在两个新仓的冻结历史核对可提取断言、HTTP 交付与一次真实修题对照。"""

import argparse
import json
import re
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

from fastapi.testclient import TestClient

from benchmarks.coding.chain_trials import _budget
from benchmarks.coding.public_cases import (
    candidate,
    checkout,
    git,
    independent_tests,
    test_nodes,
    verify,
)
from benchmarks.coding.public_localization import source_visibility
from benchmarks.coding.public_replay import codec, digest
from benchmarks.coding.public_solver import version
from benchmarks.coding.source_read_trials import read_window, write
from benchmarks.coding.test_history_trials import solve_and_judge
from dmsa.errors import DMSAError
from dmsa.gradient.integrated import IntegratedRSI
from dmsa.gradient.policy import RetrievalPolicy
from dmsa.mcp_server.http.app import create_app
from dmsa.memory import CodingMemory
from dmsa.memory.adapters.test_contracts import _contracts

TASK = "26cf754"
SORTED = "3ac358631f58c1347f1d6d2d92784117db0f38ed"


def fixture_audit(repo, revision):
    """在判分后用父版的两个上游样本实测四种方向，结果独立于解题器。"""
    probe = """import json, sys
from pathlib import Path
root = Path.cwd().resolve()
sys.path[:0] = [str(root), str(root / 'tests')]
import bidict
import bidict_test_fixtures as fixtures
assert Path(bidict.__file__).resolve().is_relative_to(root)
assert Path(fixtures.__file__).resolve().is_relative_to(root)
stored, lookup = fixtures.AsymStored(), fixtures.AsymLookup()
values = dict(stored_eq_lookup=stored == lookup, lookup_eq_stored=lookup == stored,
              stored_dict_hit=lookup in {stored: 1}, lookup_dict_hit=stored in {lookup: 1})
sys.stdout.write(json.dumps(values))
"""
    with tempfile.TemporaryDirectory() as tmp:
        checkout(repo, revision, Path(tmp))
        result = subprocess.run(
            [sys.executable, "-IB", "-c", probe], cwd=tmp, capture_output=True, timeout=30
        )
    if result.returncode:
        raise DMSAError(
            "parent fixture unavailable: " + result.stderr.decode("utf8", "replace")[-400:]
        )
    return {
        "revision": revision,
        "recipe_hash": digest(probe),
        "observed": json.loads(result.stdout),
    }


def capture(repo, revision, query, *, followup=None):
    """以完整历史测试文件为工具输入；核对实际数据库和普通搜索的来源。"""
    names = git(repo, "ls-tree", "-r", "--name-only", revision, "tests").decode().splitlines()
    counts = Counter()
    turns = []
    for path in names:
        if not path.endswith(".py"):
            continue
        source = git(repo, "show", f"{revision}:{path}").decode("utf8")
        if len(source) > 200_000:
            continue
        fence = chr(96) * 3
        body = f"{fence}python path={path}\n{source}\n{fence}"
        counts.update(r[1] for r in _contracts(body))
        turns.append(
            {
                "request_id": digest([revision, path]),
                "session_id": revision,
                "messages": [{"role": "tool", "content": body}],
            }
        )
    with tempfile.TemporaryDirectory() as tmp:
        policy = RetrievalPolicy().changed(history_chain=2)
        mem = CodingMemory(Path(tmp) / "replay.db", policy=policy.search)
        try:
            with TestClient(
                create_app(mem, "local", IntegratedRSI(mem, frozen=policy)),
                headers={"Authorization": "Bearer local"},
            ) as http:
                scope = {"user_id": "transfer", "repo": repo.name}
                for turn in turns:
                    http.post("/add", json={**scope, **turn}).raise_for_status()
                response = http.post("/search", json={**scope, "query": query, "top_k": 5})
                response.raise_for_status()
                raw = "\n".join(r["content"] for r in response.json()["data"])
                if followup:
                    for receipt in followup(raw):
                        http.post(
                            "/add",
                            json={
                                **scope,
                                "session_id": revision,
                                "request_id": digest(receipt),
                                "messages": [{"role": "tool", "content": receipt}],
                            },
                        ).raise_for_status()
                    response = http.post("/search", json={**scope, "query": query, "top_k": 5})
                    response.raise_for_status()
                    raw = "\n".join(r["content"] for r in response.json()["data"])
                reverse = None
                if repo.name == "sortedcontainers":
                    opposite = (
                        "When a SortedList copy changes, what happens to the original SortedList?"
                    )
                    check = http.post("/search", json={**scope, "query": opposite, "top_k": 5})
                    check.raise_for_status()
                    reverse = {
                        "query": opposite,
                        "delivered": any(
                            "historical_expectation=" in hit["content"].partition("[request=")[0]
                            for hit in check.json()["data"]
                        ),
                    }
                stored = dict(
                    mem.store.db.execute(
                        "SELECT family,count(*) FROM test_contracts GROUP BY family"
                    )
                )
        finally:
            mem.close()
    head = raw.partition("[request=")[0]
    match = re.search(
        r"^historical_(?:expectation|test_doc)=[^\n]+(?:\nchars=\d+ [^\n]+)+", head, re.M
    )
    note = match[0] if match else ""
    return {
        "revision": revision,
        "files_sent": len(turns),
        "source_counts": dict(counts),
        "stored_counts": stored,
        "query": query,
        "note": note,
        "reverse": reverse,
        "history_hash": digest(turns),
    }, raw


def run(lab, output, *, paired_note=False):
    """冻结新仓输入后跑上游裁判；正控负控和模型解答单独记账。"""
    repo = lab / "sources" / "bidict"
    case = candidate(repo, TASK, "bug")
    captures = {}
    for name, rev, q in (
        (
            "sortedcontainers",
            SORTED,
            "SortedList: when the original changes, what happens to the copy?",
        ),
        ("bidict", case["revision"], case["query"]),
    ):
        captures[name], raw = capture(lab / "sources" / name, rev, q)
        if (name == "sortedcontainers" or paired_note) and captures[name]["note"]:
            node = captures[name]["note"].splitlines()[0].split()[0].partition("=")[2]
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                checkout(lab / "sources" / name, rev, root)
                code, log = independent_tests(lab / "sources" / name, rev, root, [node])
                captures[name]["replayed_test"] = {"node": node, "exit": code, "log": log}
    tok, model = codec(), version()
    note = captures["bidict"]["note"]
    delivered = _budget(tok, raw)
    if paired_note:
        if not note.startswith("historical_test_doc=") or note not in delivered:
            raise DMSAError("note not fully delivered in frozen budget")
        base = read_window(tok, delivered.replace(note, "", 1))
    else:
        base = _budget(tok, raw.replace(note + "\n", "", 1) if note else raw)
    windows = {"baseline": base, "test_doc" if paired_note else "assertions": delivered}
    checks = verify(repo, case)
    if checks["status"] != "ready":
        raise DMSAError("upstream judge unavailable")
    # 只从父版未更改的节点中选择一个执行既有行为的抽查。
    mod = "tests/test_bidict.py"
    names = test_nodes(git(repo, "show", case["revision"] + ":" + mod))
    guards = []
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        checkout(repo, case["revision"], root)
        for name in sorted(names):
            node = mod + "::" + name
            if (
                node not in case["nodes"]
                and independent_tests(repo, case["revision"], root, [node])[0] == 0
            ):
                guards.append(node)
                break
    if not guards:
        raise DMSAError("no runnable parent control test")
    schedules = [256, 384, 512] if paired_note else [256]
    plan = {
        "model": model,
        "first_limits": schedules,
        "case": case,
        "captures": {
            name: {k: v for k, v in cap.items() if k != "replayed_test"}
            for name, cap in captures.items()
        },
        "guards": guards,
        "evidence": windows,
    }
    write(lab / "plans" / (digest(plan) + ".json"), plan)
    rows = []
    item = {"case": case, "guards": guards}
    arms = [(name, limit) for limit in schedules for name in windows]
    for repeat in range(2):
        for arm, limit in arms if not repeat else reversed(arms):
            answer = solve_and_judge(
                repo,
                item,
                windows[arm],
                model,
                lab / "fresh-answers" / str(repeat),
                [None, None],
                tok,
                first_limit=limit,
                scoped=True,
                audit=True,
            )
            rows.append(
                {"arm": arm, "repeat": repeat, "evidence_hash": digest(windows[arm]), **answer}
            )
    write(
        output,
        {
            "model": model,
            "plan": digest(plan),
            "captures": captures,
            "guards": guards,
            "nodes": case["nodes"],
            "calibration": checks,
            "rows": rows,
            "memory_tokens": 256,
            **(
                {"output_schedules": [[n, 512 - n] for n in schedules]}
                if paired_note
                else {"output_limits": [256, 256]}
            ),
            **(
                {
                    "postsolve_fixture_audit": fixture_audit(repo, case["revision"]),
                    "postsolve_source_visibility": source_visibility(repo, case),
                }
                if paired_note
                else {}
            ),
        },
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("lab", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--paired-note", action="store_true")
    args = parser.parse_args()
    run(args.lab.resolve(), args.output.resolve(), paired_note=args.paired_note)
