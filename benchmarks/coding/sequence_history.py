"""从题目前的源码及测试实际生成 Add/Search 回执和可独立复测的候选反馈。"""

import ast
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from fastapi.testclient import TestClient

from benchmarks.coding.public_replay import digest
from dmsa.errors import DMSAError
from dmsa.gradient.integrated import IntegratedRSI
from dmsa.gradient.policy import RetrievalPolicy
from dmsa.mcp_server.http.app import create_app
from dmsa.memory import CodingMemory, invariant_baseline, invariant_examples, invariant_witness

DRIVER = Path(__file__).with_name("sequence_probe.py").resolve()
TEST = "toolz/tests/test_itertoolz.py"
MODULE = "toolz/itertoolz.py"


def function(root, path, name):
    """按冻结的公开名字定位当前文件里的唯一顶层定义。"""
    text = (root / path).read_text("utf8")
    matches = [n for n in ast.parse(text).body if isinstance(n, ast.FunctionDef) and n.name == name]
    if len(matches) != 1:
        raise DMSAError("expected one historical definition: " + name)
    stmt = matches[0]
    lines = text.splitlines()[stmt.lineno - 1 : stmt.end_lineno]
    return "\n".join(lines), "\n".join(f"{n}|{s}" for n, s in enumerate(lines, stmt.lineno))


def samples(root, operation, *, example_runs=None):
    """两次在新进程运行同一配方，保留实际值；未完整观察时终止比较。"""
    repeated = []
    for _ in range(2):
        proc = subprocess.run(
            [sys.executable, "-IB", str(DRIVER), operation],
            cwd=root,
            capture_output=True,
            timeout=12,
        )
        if proc.returncode:
            raise DMSAError(
                "sequence probe unavailable: " + proc.stderr.decode("utf8", "replace")[-250:]
            )
        value = json.loads(proc.stdout)
        if not value or any(set(row) != {"input", "expected", "actual"} for row in value.values()):
            raise DMSAError("malformed sequence observations")
        repeated.append(value)
    if repeated[0] != repeated[1]:
        raise DMSAError("unstable raw observations")
    if example_runs is not None:
        example_runs.extend(
            {
                k: (v["input"], json.dumps(v["expected"]), json.dumps(v["actual"]))
                for k, v in run.items()
            }
            for run in repeated
        )
    return repeated[0], [
        {key: row["expected"] == row["actual"] for key, row in v.items()} for v in repeated
    ]


def prepare(root, revision, query, name):
    """从普通 HTTP Add/Search 取原出处，再绑定同一提交的客户端检查。"""
    source, _ = function(root, TEST, "test_" + name)
    node = TEST + "::test_" + name
    examples = []
    parent, runs = samples(root, name, example_runs=examples)
    recipe = digest([DRIVER.read_text("utf8"), name, sys.version.split()[0], source])
    scope = {"repo": "toolz", "user_id": "retry-study"}
    with tempfile.TemporaryDirectory() as tmp:
        policy = RetrievalPolicy().changed(history_chain=2)
        memory = CodingMemory(Path(tmp) / "memory.db", policy=policy.search)
        try:
            with TestClient(
                create_app(memory, "local", IntegratedRSI(memory, frozen=policy)),
                headers={"Authorization": "Bearer local"},
            ) as http:

                def add(body):
                    http.post(
                        "/add",
                        json={
                            **scope,
                            "session_id": revision,
                            "request_id": digest(body),
                            "messages": [{"role": "tool", "content": body}],
                        },
                    ).raise_for_status()

                def search():
                    r = http.post("/search", json={**scope, "query": query, "top_k": 5})
                    r.raise_for_status()
                    return "\n".join(
                        hit["content"].partition("[request=")[0] for hit in r.json()["data"]
                    )

                fence = chr(96) * 3
                add(f"{fence}python path={TEST}\n{source}\n{fence}")
                header = search()
                anchor = re.search(
                    r"^historical_expectation=(\S+) source_message=([a-f0-9]{64})\n"
                    r"chars=\d+ (assert [^\n]+)$",
                    header,
                    re.M,
                )
                if not anchor or anchor[1] != node or anchor[3] not in source:
                    raise DMSAError("ordinary search did not cite the historical test")
                record = invariant_baseline(anchor[2], node, revision, recipe, runs)
                if not record.failing or not record.control:
                    raise DMSAError("no parent failure and matching positive control")
                add(record.encode())
                add(invariant_examples(record, examples))
                full = search()
                expected = (
                    f"historical_invariants={record.passed}/{record.total} recipe={recipe} "
                    f"baseline={record.baseline} rev={revision} @"
                )
                if not re.search(
                    "^" + re.escape(expected) + r"[a-f0-9]{64}$", full, re.M
                ) or not all(
                    line in full.splitlines()
                    for line in (
                        f"parent_failed_check={record.failing}",
                        f"parent_passed_control={record.control}",
                        anchor[0].splitlines()[0],
                    )
                ):
                    raise DMSAError("linked historical baseline not delivered")
                for label, key in (
                    ("parent_failure_example", record.failing),
                    ("parent_control_example", record.control),
                ):
                    row = examples[0][key]
                    payload = json.dumps(
                        dict(zip(("input", "expected", "observed"), row, strict=True)),
                        separators=(",", ":"),
                    )
                    if label + "=" + payload not in full.splitlines():
                        raise DMSAError("ordinary search lost or changed the historical example")
        finally:
            memory.close()
    return record, parent, runs[0], anchor[3], full


def verdict(record, parent, baseline, observed, runs):
    """只根据真实运行的差异生成纠错文字；核验输入、参考值与冻结基线一致。"""
    if parent.keys() != observed.keys() or any(
        (v["input"], v["expected"]) != (observed[k]["input"], observed[k]["expected"])
        for k, v in parent.items()
    ):
        raise DMSAError("candidate input or reference changed")
    state, failed, control = invariant_witness(record, record.recipe, baseline, runs)
    lines = []
    for label, key in (("Failed", failed), ("Passed control", control)):
        if key:
            row = observed[key]
            lines.append(
                f"{label}: {row['input']}; expected {json.dumps(row['expected'])}, "
                f"observed {json.dumps(row['actual'])}."
            )
    return {
        "state": state,
        "failed": failed,
        "control": control,
        "feedback": "\n".join(lines),
        "passed": sum(runs[0].values()),
        "lost": sorted(k for k, ok in baseline.items() if ok and not runs[0][k]),
        "gained": sorted(k for k, ok in baseline.items() if not ok and runs[0][k]),
        "total": len(runs[0]),
    }
