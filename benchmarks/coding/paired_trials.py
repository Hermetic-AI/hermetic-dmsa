"""从本地固定提交、独立测试和解题器生成 RSI 发布门禁的配对输入。"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path
from typing import Any

from benchmarks.coding.selftest.agent import run_agent
from dmsa.gradient.policy import RetrievalPolicy
from dmsa.gradient.replay_models import digest
from dmsa.memory import CodingMemory, SearchPolicy, SourceMessage, estimate_tokens


def _solve(
    archive: bytes, test_body: bytes, query: str, evidence: list[str], solver: list[str], seed: int
) -> int:
    """为每臂解压独立仓库，解题结束后写入保留测试并执行。"""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "checkout"
        with zipfile.ZipFile(io.BytesIO(archive)) as files:
            files.extractall(root)
        if solver:
            result = run_agent(
                solver,
                {"repo_path": str(root), "query": query, "evidence": evidence, "seed": seed},
                600,
            )
            if result.return_code:
                raise ValueError("solver failed; trial is incomplete")
        test = Path(tmp) / "evaluation" / "test_heldout.py"
        test.parent.mkdir()
        test.write_bytes(test_body)
        checked = subprocess.run(
            [sys.executable, "-m", "pytest", "-q", "--noconftest", str(test)],
            cwd=root,
            env={
                **os.environ,
                "PYTHONPATH": str(root) + os.pathsep + str(root / "src"),
                "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
            },
            capture_output=True,
            timeout=120,
        )
        if checked.returncode not in (0, 1):
            raise ValueError("independent tests did not run to completion")
        return checked.returncode


def _evidence(
    task: dict[str, Any], policy: SearchPolicy, view: str
) -> tuple[list[str], float, float]:
    start = time.perf_counter()
    mem = CodingMemory(":memory:", policy=policy)
    try:
        start = time.perf_counter()
        count = 0
        for turn in task["history"]:
            msgs = [SourceMessage(m["role"], m["content"]) for m in turn["messages"]]
            count += len(msgs)
            mem.add(turn["request_id"], "trial", turn["session_id"], msgs)
        add_ms = (time.perf_counter() - start) * 1000 * 100 / max(1, count)
        start = time.perf_counter()
        hits = mem.search(task["query"], "trial", 100)
        if view == "none":
            evidence = []
        elif view in ("oracle", "control"):
            # Both controls reference existing history chunks, never the held-out answer.
            lookup = {r["id"]: r["text"] for r in mem.store.rows("trial")}
            evidence = [str(lookup[cid]) for cid in task[view + "_ids"]]
        elif view == "search":
            evidence = [h.content for h in hits]
        else:
            raise ValueError("unknown comparison view")
        if sum(estimate_tokens(t) for t in evidence) > policy.max_tokens:
            raise ValueError("control evidence exceeds shared context budget")
        return evidence, add_ms, (time.perf_counter() - start) * 1000
    finally:
        mem.close()


def collect(manifest: dict[str, Any], parent: Path) -> dict[str, Any]:
    """开发集与留出仓共用冻结模型、历史、测试和解题器参数。"""
    repo_names: dict[Path, str] = {}
    rows = []
    controls = []
    for task in manifest["tasks"]:
        repo = (parent / task["checkout"]).resolve()
        if repo_names.setdefault(repo, task["repo"]) != task["repo"]:
            raise ValueError("one checkout must have one repository identity")
        rev = subprocess.check_output(
            ["git", "rev-parse", "--verify", task["revision"] + "^{commit}"], cwd=repo, text=True
        ).strip()
        archive = subprocess.check_output(["git", "archive", "--format=zip", rev], cwd=repo)
        tests = (parent / task["test_file"]).read_bytes()
        if _solve(archive, tests, task["query"], [], [], task["seed"]) == 0:
            raise ValueError("initial revision already passes held-out tests")
        solver = manifest["solver_argv"]
        if not solver:
            raise ValueError("an explicit local solver is required")
        base = RetrievalPolicy.from_dict(manifest["baseline"]).search
        base_ev, base_add, base_search = _evidence(task, base, "search")
        base_exit = _solve(archive, tests, task["query"], base_ev, solver, task["seed"])
        metadata = {k: task[k] for k in ("repo", "task", "kind", "noise", "seed", "split")}
        metadata.update(
            revision=rev,
            model=manifest["model"],
            history_hash=digest(task["history"]),
            test_hash=hashlib.sha256(tests).hexdigest(),
        )
        for name, params in manifest["policies"].items():
            policy = RetrievalPolicy.from_dict(params).search
            if (policy.max_chars, policy.max_tokens) != (base.max_chars, base.max_tokens):
                raise ValueError("compared policies must share the evidence budget")
            ev, add, search = _evidence(task, policy, "search")
            rows.append(
                dict(
                    metadata,
                    policy=name,
                    baseline_exit=base_exit,
                    candidate_exit=_solve(archive, tests, task["query"], ev, solver, task["seed"]),
                    baseline_tokens=sum(map(estimate_tokens, base_ev)),
                    candidate_tokens=sum(map(estimate_tokens, ev)),
                    add_delta_ms=add - base_add,
                    search_delta_ms=search - base_search,
                    baseline_evidence=base_ev,
                    candidate_evidence=ev,
                )
            )
        for view in ("none", "oracle", "control"):
            if view != "none" and view + "_ids" not in task:
                continue
            ev, _, _ = _evidence(task, base, view)
            controls.append(
                dict(
                    metadata,
                    view=view,
                    evidence=ev,
                    tokens=sum(map(estimate_tokens, ev)),
                    test_exit=_solve(archive, tests, task["query"], ev, solver, task["seed"]),
                )
            )
    return {"policies": manifest["policies"], "rows": rows, "controls": controls}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    data = collect(json.loads(args.manifest.read_text(encoding="utf8")), args.manifest.parent)
    args.output.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf8")
