"""真修复可表达性上限（确定性，不耗模型预算）：gold 行区间是否落在可编辑展示面内。

为什么先行：行区间 / 语句菜单 / SEARCH/REPLACE 三种表面都只允许编辑已展示行；若真修复
需要改未展示的行，任何表面都表达不了，模型预算花下去也是结构性 0。测试文件的改动由
判分侧消费，不算编辑目标，单独计数排除。
"""

from __future__ import annotations

import re
import shutil
import tempfile
from pathlib import Path
from typing import Any

from benchmarks.coding.budget_inputs import item_inputs
from benchmarks.coding.frozen_ablation import frozen_reads
from benchmarks.coding.public_cases import checkout, git
from benchmarks.coding.public_solver import excerpts, package_files

MODIFY = "modify"
INSERT = "insert"


def gold_hunks(repo: Path, case: dict[str, Any]) -> list[tuple[str, int, int]]:
    """抽取真修复（revision→task）触碰的 (文件, 旧行起点, 旧行数) 行区间。"""
    raw = git(repo, "diff", "-U0", case["revision"], case["task"]).decode("utf8")
    hunks: list[tuple[str, int, int]] = []
    path = ""
    for line in raw.splitlines():
        head = re.match(r"^\+\+\+ b/(\S+)$", line)
        if head:
            path = head.group(1)
            continue
        span = re.match(r"^@@ -(\d+)(?:,(\d+))? \+\d+(?:,\d+)? @@", line)
        if span and path.endswith(".py"):
            start = int(span.group(1))
            length = int(span.group(2) or "1")
            hunks.append((path, start, length))
    return hunks


def shown_lines(sources: dict[str, str]) -> dict[str, set[int]]:
    """从编号行重建展示面：文件到展示行号集合。"""
    shown: dict[str, set[int]] = {}
    for name, excerpt in sources.items():
        rows = shown.setdefault(name, set())
        for row in excerpt.splitlines():
            number, sep, _ = row.partition("|")
            if sep and re.fullmatch(r"[1-9][0-9]{0,8}", number):
                rows.add(int(number))
    return shown


def _hunk_verdicts(
    hunks: list[tuple[str, int, int]], editable: set[str], shown: dict[str, set[int]]
) -> list[dict[str, Any]]:
    """逐 hunk 判定：是否属于编辑目标、锚点/行区间是否都在展示面内。"""
    verdicts = []
    for path, start, length in hunks:
        if path not in editable:
            verdicts.append({"hunk": f"{path}:{start}+{length}", "kind": "test_or_other"})
            continue
        rows = shown.get(path, set())
        kind = MODIFY if length else INSERT
        if kind == MODIFY:
            expressible = set(range(start, start + length)) <= rows
            reason = "lines_shown" if expressible else "lines_unshown"
        else:
            expressible = start in rows or start + 1 in rows
            reason = "anchor_shown" if expressible else "anchor_unshown"
        verdicts.append(
            {
                "hunk": f"{path}:{start}+{length}",
                "kind": kind,
                "file_in_surface": path in shown,
                "expressible": expressible,
                "reason": reason,
            }
        )
    return verdicts


def oracle_row(item: dict[str, Any], labs: list[Path]) -> dict[str, Any]:
    """逐题报告真修复是否可被「只编辑展示行」的表面表达。"""
    repo, case, _ = item_inputs(item, labs)
    root = Path(tempfile.mkdtemp())
    try:
        checkout(repo, case["revision"], root)
        sources = excerpts(root, case["query"], item["project"])
        editable = set(package_files(root, item["project"]))
        for read in frozen_reads(root, item["previous_points"]):
            if read is not None and (read.path in sources or read.path in editable):
                sources[read.path] = sources.get(read.path, "") + "\n" + read.numbered
        shown = shown_lines(sources)
        hunks = gold_hunks(repo, case)
        verdicts = _hunk_verdicts(hunks, editable, shown)
        targets = [v for v in verdicts if v["kind"] != "test_or_other"]
        return {
            "project": item["project"],
            "task": item["task"],
            "noise": item["noise"],
            "split": item["split"],
            "gold_hunks": len(hunks),
            "source_hunks": len(targets),
            "excluded_test_hunks": len(verdicts) - len(targets),
            "hunk_verdicts": verdicts,
            "expressible_upper_bound": bool(targets)
            and all(v["expressible"] for v in targets),
        }
    finally:
        shutil.rmtree(root, ignore_errors=True)
