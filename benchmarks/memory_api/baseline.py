"""基线冻结。

基线必须能回答三个问题: 跑的是哪一份源码、用的哪一套输入、按哪一版评分器
判分。因此冻结内容包含: 源码版本与未提交改动、运行环境、检索参数、输入
摘要、评分器版本、每侧数据库状态。

**当前工作副本可能已经包含其他方向的未提交改动**, 所以这里如实记录
``worktree_dirty`` 与改动清单, 不把这样的状态冒充「原始系统」。
"""

from __future__ import annotations

import hashlib
import platform
import sqlite3
import subprocess
import sys
from pathlib import Path
from typing import Any

from benchmarks.memory_api.spec import digest

SCORER_VERSION = "memory-api-judge/1.0.0"
REPO_ROOT = Path(__file__).resolve().parents[2]


def _git(args: list[str]) -> str | None:
    """跑一条 git 命令, 失败返回 None。"""
    try:
        completed = subprocess.run(
            ["git", *args],
            cwd=REPO_ROOT,
            capture_output=True,
            encoding="utf8",
            errors="replace",
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if completed.returncode != 0:
        return None
    return completed.stdout.strip()


def _source_digest(root: Path) -> dict[str, Any]:
    """对源码树取稳定摘要, 把结果绑定到产生它的那份代码。"""
    files: list[tuple[str, str]] = []
    for path in sorted(root.rglob("*.py")):
        try:
            content = path.read_bytes()
        except OSError:
            continue
        files.append(
            (
                str(path.relative_to(root)).replace("\\", "/"),
                hashlib.sha256(content).hexdigest(),
            )
        )
    joined = "\n".join(f"{name}:{digest}" for name, digest in files)
    return {
        "root": str(root),
        "file_count": len(files),
        "digest": hashlib.sha256(joined.encode("utf8")).hexdigest(),
    }


def git_state() -> dict[str, Any]:
    """记录源码版本与未提交改动。"""
    revision = _git(["rev-parse", "HEAD"])
    branch = _git(["rev-parse", "--abbrev-ref", "HEAD"])
    porcelain = _git(["status", "--porcelain"]) or ""
    lines = [line for line in porcelain.splitlines() if line.strip()]
    modified: list[str] = []
    untracked: list[str] = []
    deleted: list[str] = []
    for line in lines:
        code, _, name = line[:2], line[2], line[3:]
        if code == "??":
            untracked.append(name)
        elif "D" in code:
            deleted.append(name)
        else:
            modified.append(name)
    foreign = sorted(
        path
        for path in untracked
        if path.startswith("src/") or path.startswith("benchmarks/") or path.startswith("tests/")
    )
    diff = _git(["diff", "HEAD", "--stat"]) or ""
    return {
        "revision": revision,
        "branch": branch,
        "worktree_dirty": bool(lines),
        "baseline_kind": "pristine" if not lines else "dirty_worktree_snapshot",
        "modified_paths": sorted(modified),
        "untracked_paths": sorted(untracked),
        "deleted_paths": sorted(deleted),
        "untracked_source_paths": foreign,
        "untracked_source_count": len(foreign),
        "diff_stat": diff,
        "diff_digest": hashlib.sha256(diff.encode("utf8")).hexdigest(),
        "source_digest": _source_digest(REPO_ROOT / "src" / "dmsa"),
        "integrity_note": (
            "工作副本含未提交改动: 该结果只能作为「当前副本基线」, "
            "不能当作未改动前的原始系统基线"
            if lines
            else "工作副本干净: 可作为原始系统基线"
        ),
    }


def runtime_state() -> dict[str, Any]:
    """记录运行环境。"""
    return {
        "python": sys.version.split()[0],
        "python_full": sys.version,
        "implementation": platform.python_implementation(),
        "platform": platform.platform(),
        "machine": platform.machine(),
        "sqlite": sqlite3.sqlite_version,
        "cwd": str(Path.cwd()),
    }


def policy_state() -> dict[str, Any]:
    """记录检索参数（默认 SearchPolicy, 无向量模型, 无 RSI）。

    产品当前无法导入时（例如其他方向正在改代码), 这里如实记「取不到」, 不让
    评测因为环境问题崩掉。
    """
    try:
        from dmsa.memory import SearchPolicy
    except Exception as exc:  # 任何导入异常都算环境状态
        return {
            "available": False,
            "reason": f"{type(exc).__name__}: {exc}",
            "embedder": None,
            "vector_index": None,
            "rsi": None,
            "default_top_k": 5,
        }
    policy = SearchPolicy()
    return {
        "search_policy": {
            key: getattr(policy, key)
            for key in sorted(vars(policy)) if not key.startswith("_")
        },
        "embedder": None,
        "vector_index": None,
        "rsi": None,
        "default_top_k": 5,
    }


def input_state(cases_path: Path, gold_path: Path) -> dict[str, Any]:
    """记录输入摘要与评分器版本。"""
    cases_text = cases_path.read_text(encoding="utf8")
    gold_text = gold_path.read_text(encoding="utf8")
    return {
        "cases_path": str(cases_path),
        "cases_digest": hashlib.sha256(cases_text.encode("utf8")).hexdigest(),
        "cases_lines": len([line for line in cases_text.splitlines() if line.strip()]),
        "gold_path": str(gold_path),
        "gold_digest": hashlib.sha256(gold_text.encode("utf8")).hexdigest(),
        "gold_lines": len([line for line in gold_text.splitlines() if line.strip()]),
        "scorer_version": SCORER_VERSION,
        "scorer_digest": digest({"scorer": SCORER_VERSION, "rules": "memory_api.judge/1"}),
    }


def capture_baseline(
    *,
    cases_path: Path,
    gold_path: Path,
    arm: str,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """汇总一份基线快照。"""
    payload = {
        "arm": arm,
        "source": git_state(),
        "runtime": runtime_state(),
        "policy": policy_state(),
        "inputs": input_state(cases_path, gold_path),
    }
    if extra:
        payload.update(extra)
    return payload


__all__ = [
    "REPO_ROOT",
    "SCORER_VERSION",
    "capture_baseline",
    "git_state",
    "input_state",
    "policy_state",
    "runtime_state",
]
