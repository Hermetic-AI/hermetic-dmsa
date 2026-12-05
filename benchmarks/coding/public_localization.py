"""Post-hoc source visibility audit. Gold line locations never enter solver prompts."""

from __future__ import annotations

import argparse
import json
import re
import tempfile
from pathlib import Path

from benchmarks.coding.public_cases import COMMITS, checkout, git
from benchmarks.coding.public_solver import excerpts


def gold_spans(root: Path, case: dict) -> list[tuple[str, range]]:
    """解析上游补丁在父版本的区间，仅供冻结后的审计。"""
    prefix = (
        "src/"
        if git(root, "ls-tree", "--name-only", case["revision"], "src").strip()
        else case["repo"].replace("-", "_") + "/"
    )
    patch = git(
        root,
        "diff",
        "--no-renames",
        "--unified=0",
        case["revision"],
        case["task"],
        "--",
        prefix,
    ).decode("utf8", "replace")
    hunks = []
    path = ""
    for line in patch.splitlines():
        if line.startswith("diff --git a/"):
            path = line.partition(" b/")[2]
        elif line.startswith("@@ ") and path.endswith(".py"):
            match = re.match(r"@@ -(\d+)(?:,(\d+))? ", line)
            if match:
                first = int(match[1])
                count = int(match[2] or 1)
                # Insertions can be made by rewriting either adjacent permitted line.
                span = range(first, first + count) if count else range(first, first + 2)
                hunks.append((path, span))
    return hunks


def source_visibility(repo: Path, case: dict) -> dict:
    """判分后重建父版源码窗口，分别计数展示的文件与命中的改动区间。"""
    with tempfile.TemporaryDirectory() as tmp:
        checkout(repo, case["revision"], Path(tmp))
        shown = excerpts(Path(tmp), case["query"], case["repo"])
    visible = {
        path: {int(n) for n in re.findall(r"^(\d+)\|", body, re.M)} for path, body in shown.items()
    }
    hunks = gold_spans(repo, case)
    return {
        "gold_hunks": len(hunks),
        "visible_hunks": sum(bool(visible.get(p, set()).intersection(span)) for p, span in hunks),
        "touched_file_visible": any(p in visible for p, _ in hunks),
    }


def run(lab: Path) -> None:
    """Measure how many base-side gold hunks intersect the fixed solver edit surface."""
    summary = []
    for repo, groups in COMMITS.items():
        root = lab / "sources" / repo
        for ref in " ".join(groups).split():
            case = json.loads((lab / "cases" / (repo + "-" + ref + ".json")).read_text("utf8"))
            summary.append(
                {
                    "repo": repo,
                    "task": ref,
                    "split": case["split"],
                    "kind": case["kind"],
                    **source_visibility(root, case),
                }
            )
    (lab / "source-visibility.json").write_text(json.dumps(summary, indent=2), encoding="utf8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("lab", type=Path)
    run(parser.parse_args().lab.resolve())
