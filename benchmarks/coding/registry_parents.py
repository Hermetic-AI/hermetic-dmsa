"""补齐任务登记表里为空的 ``parent_revision``（goal 提示词 P0-C 第 5 步）.

登记表的 ``parent_revision`` 是题目的截止点（参考修复提交的父版本）, 截止点可见性、
配对键与跨轮去重都依赖它; 现表 67 条全部为空。本模块只用 git 事实补空值:
``git rev-parse <target>^`` —— 不从计划文件抄、不猜。

纪律: 只改空值; 已有值的一条不动, 与 git 父版本不一致时单列 ``mismatch`` 交人核对;
检出不在盘上的仓库如实记 ``checkout_missing`` 并保持为空。
"""

from __future__ import annotations

import argparse
import json
import subprocess
from dataclasses import asdict
from pathlib import Path
from typing import Any

from benchmarks.coding.task_registry import TaskRecord, TaskRegistry
from dmsa.errors import DMSAError
from dmsa.observability.logging import get_logger

LOG = get_logger(__name__)


def checkout_of(labs: list[Path], repo: str) -> Path | None:
    """在多个实验目录里找仓库检出; 都没有时返回 None。"""
    for lab in labs:
        if (lab / "sources" / repo / ".git").exists():
            return lab / "sources" / repo
    return None


def parent_revision(repo: Path, target: str) -> str:
    """目标提交的父版本; 提交不存在时抛 DMSAError, 不留空猜测。"""
    run = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", target + "^"],
        capture_output=True,
        text=True,
        timeout=30,
        shell=False,
        check=False,
    )
    if run.returncode != 0:
        raise DMSAError(
            f"git rev-parse failed for {repo.name}/{target[:7]}: {run.stderr.strip()[:160]}"
        )
    return run.stdout.strip()


def fill(registry_path: Path, labs: list[Path], *, save: bool = True) -> dict[str, Any]:
    """逐条补空 ``parent_revision``; 返回已补 / 缺检出 / 不一致的清单。"""
    registry = TaskRegistry(registry_path)
    filled: list[str] = []
    missing: list[str] = []
    mismatch: list[str] = []
    checkouts = {
        path: checkout_of(labs, path) for path in {r.repo for r in registry_all(registry_path)}
    }
    updates: list[TaskRecord] = []
    for record in registry_all(registry_path):
        current = registry.get(record.repo, record.task_id)
        assert current is not None  # narrowing for mypy
        repo = checkouts[current.repo]
        label = f"{current.repo}/{current.task_id[:7]}"
        if repo is None:
            missing.append(f"{label} checkout_missing")
            continue
        try:
            parent = parent_revision(repo, current.target_revision)
        except DMSAError as exc:
            missing.append(f"{label} {exc}"[:160])
            continue
        if current.parent_revision:
            if current.parent_revision != parent:
                mismatch.append(f"{label} registry={current.parent_revision[:7]} git={parent[:7]}")
            continue
        updates.append(TaskRecord(**{**asdict(current), "parent_revision": parent}))
        filled.append(label)
    if save and updates:
        registry.register(updates, replace=True)
    return {"filled": filled, "not_filled": missing, "mismatch": mismatch}


def registry_all(registry_path: Path) -> list[TaskRecord]:
    """从登记表文件读出全部条目（文件是公开的数据格式）。"""
    payload = json.loads(registry_path.read_text("utf8"))
    return [TaskRecord(**task) for task in payload.get("tasks", [])]


def main() -> None:
    """按命令行补齐登记表的父版本并落盘。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--registry", type=Path, required=True)
    parser.add_argument("--lab", type=Path, action="append", required=True)
    args = parser.parse_args()
    report = fill(args.registry.resolve(), [lab.resolve() for lab in args.lab])
    LOG.info(
        "parent revisions filled",
        filled=len(report["filled"]),
        not_filled=len(report["not_filled"]),
        mismatch=len(report["mismatch"]),
    )


if __name__ == "__main__":
    main()
