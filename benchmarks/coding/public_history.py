"""Chronological evidence and old/new writer-reader process isolation for public tasks."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

# 主题过滤和源码过滤分开，普通的 from typing import 不应吞掉整个业务文件。
PATCH_EXCLUDE = re.compile(r"vulnerab|injection|malicious|exploit|untrusted|symlink|security", re.I)
EXCLUDE = re.compile(
    PATCH_EXCLUDE.pattern + r"|workflow|ci\(|bump|chore|typing|benchmark|formatting only", re.I
)


def commit_diff(repo: Path, ref: str, budget: int = 1800) -> tuple[str, str]:
    """读取同一提交的候选文件，在总字符上限内保留带路径和行号的原始差异。"""
    from benchmarks.coding.public_cases import git

    paths = git(repo, "diff-tree", "--root", "--no-commit-id", "--name-only", "-r", ref)
    scripts = [
        p
        for p in paths.decode().splitlines()
        if p.endswith(".py") and not p.startswith(("tests/", "test/", "docs/", "scripts/"))
    ]
    if not scripts:
        return "", ""
    raw = git(repo, "show", "--format=", "--unified=2", ref, "--", *scripts).decode(
        "utf8", "replace"
    )
    return raw, pack_diff(raw, budget)


def pack_diff(raw: str, budget: int) -> str:
    """按文件保留完整差异块；空间不足时跳过，避免输出半个修改。"""
    sections = []
    for block in re.split(r"(?=^diff --git )", raw, flags=re.M):
        if PATCH_EXCLUDE.search(block):
            continue
        start = re.search(r"^--- ", block, re.M)
        if start:
            header, *hunks = re.split(r"(?=^@@ )", block[start.start() :], flags=re.M)
            if hunks:
                sections.append((header, hunks))
    if sum(len(head) + sum(map(len, hunks)) for head, hunks in sections) <= budget:
        return "".join(head + "".join(hunks) for head, hunks in sections)

    def utility(hunk: str) -> int:
        code = "\n".join(line[1:] for line in hunk.splitlines()[1:] if line.startswith(("+", " ")))
        return (
            4 * bool(re.search(r"^from [\w.]+ import ", code, re.M))
            + 2 * bool(re.search(r"^(?:async )?def \w+", code, re.M))
            + bool(re.search(r"\breturn \w+\(", code))
        )

    kept: list[str] = []
    left = budget
    for header, hunks in sections:
        # 候选差异块按价值排列；只选择能完整放入的一个块。
        for hunk in sorted(hunks, key=utility, reverse=True):
            block = header + hunk
            if len(block) <= left:
                kept.append(block)
                left -= len(block)
                break
    return "".join(kept)


def history(repo: Path, base: str, query: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Select ancestors only. Commit messages and diffs do not imply tests passed."""
    from benchmarks.coding.public_cases import git

    listing = git(
        repo, "log", base, "-250", "--no-merges", "--format=%H%x09%s", "--", "*.py"
    ).decode("utf8")
    words = set(re.findall(r"\w{3,}", query.lower())) - {
        "fix",
        "add",
        "the",
        "for",
        "and",
        "with",
        "issue",
    }
    candidates = []
    for i, line in enumerate(listing.splitlines()):
        ref, subject = line.split("\t", 1)
        if EXCLUDE.search(subject):
            continue
        tokens = set(re.findall(r"\w{3,}", subject.lower()))
        candidates.append((len(words & tokens), i, ref, subject))
    candidates.sort(key=lambda r: (-r[0], r[1]))
    groups: list[list[dict[str, Any]]] = [[], []]
    for score, idx, ref, subject in candidates:
        group = groups[0] if score else groups[1]
        if len(group) >= 4:
            continue
        _, body = commit_diff(repo, ref)
        if not body:
            continue
        group.append(
            {
                "order": idx,
                "request_id": ref,
                "session_id": ref,
                "messages": [
                    {"role": "user", "content": subject},
                    {"role": "assistant", "content": body},
                ],
            }
        )
        if all(len(g) >= 4 for g in groups):
            break
    relevant, distractors = groups
    if not relevant and distractors:
        relevant.append(distractors.pop(0))
    return sorted(relevant, key=lambda r: -r["order"]), sorted(
        distractors, key=lambda r: -r["order"]
    )


def isolated(root: Path, action: str, db: Path, payload: dict[str, Any]) -> dict[str, Any]:
    """Run precisely one version of the package in a fresh interpreter."""
    env = {**os.environ, "PYTHONPATH": str(root / "src"), "PYTHONUTF8": "1"}
    run = subprocess.run(
        [sys.executable, str(Path(__file__).resolve()), action, str(db)],
        input=json.dumps(payload),
        capture_output=True,
        encoding="utf8",
        cwd=root,
        env=env,
    )
    if run.returncode:
        raise RuntimeError(run.stderr[-1500:])
    return json.loads(run.stdout)


def worker() -> None:
    """Open a database with the writer or reader installed in this process."""
    import sqlite3

    from dmsa.memory import CodingMemory, SearchPolicy, SourceMessage

    action, filename = sys.argv[1:]
    data = json.load(sys.stdin)
    if action == "read":
        # Seal the writer arm before opening a newer reader. No writer replay during crossover.
        with sqlite3.connect(filename) as conn:
            conn.execute("INSERT OR IGNORE INTO metadata VALUES('field_provenance_v3','1')")
    memory = CodingMemory(filename, policy=SearchPolicy(**data.get("policy", {})))
    started = time.perf_counter()
    try:
        if action == "write":
            for turn in data["history"]:
                memory.add(
                    turn["request_id"],
                    "trial",
                    turn["session_id"],
                    [SourceMessage(**m) for m in turn["messages"]],
                )
            rows = memory.store.rows("trial")
            print(
                json.dumps(
                    {
                        "add_ms": (time.perf_counter() - started) * 1000,
                        "requests": len(data["history"]),
                        "reference_stored": bool(data.get("reference"))
                        and any(data["reference"] in r["text"] for r in rows),
                        "cards": sum(r["role"] == "episode" for r in rows),
                        "raw_requests": sorted(
                            {r["request_id"] for r in rows if r["role"] != "episode"}
                        ),
                    }
                )
            )
        elif action == "read":
            from contextlib import ExitStack
            from unittest.mock import patch

            from dmsa.memory.coding import retrieval

            trace = {"triggered": False, "notes": 0}

            def exact(store, scope, query, ranks, policy, as_of):
                trace["triggered"] = bool(
                    ranks and policy.diagnostic_weight and retrieval.BUG.search(query)
                )
                notes = original(store, scope, query, ranks, policy, as_of)
                trace["notes"] += len(notes)
                return notes

            def conditioned(*args):
                trace["triggered"] = True
                notes = original_conditions(*args)
                trace["notes"] += len(notes)
                return notes

            original = retrieval.discriminate
            original_conditions = getattr(retrieval, "condition_notes", None)
            with ExitStack() as stack:
                stack.enter_context(patch.object(retrieval, "discriminate", exact))
                if original_conditions:
                    stack.enter_context(patch.object(retrieval, "condition_notes", conditioned))
                hits = memory.search(data["query"], "trial", 100)
            print(
                json.dumps(
                    {
                        "text": "\n".join(h.content for h in hits),
                        "ids": [h.id for h in hits],
                        "diagnostic": trace,
                        "search_ms": (time.perf_counter() - started) * 1000,
                    }
                )
            )
        else:
            raise ValueError(action)
    finally:
        memory.close()


if __name__ == "__main__":
    worker()
