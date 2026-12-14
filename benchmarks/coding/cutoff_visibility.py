"""任务截止点的证据可见性校验（方案 §2.2: 禁止用未来的修复结果补过去的记忆）.

双相位构造器选「链上最晚通过的提交」作证据, 用于自然任务前必须回答:
该提交在任务截止点以前真的可见吗? 用未来的修复结果补过去的记忆, 对照就
失效了。本模块给出两种口径的校验:

- 链序口径: 提交链是有序清单, 判定解决点提交在链上是否不晚于截止提交;
- 祖先口径: 对真实仓库跑 ``git merge-base --is-ancestor``（shell=False）,
  截止提交是解决点的后代才可见。

四类结论: ``visible``（可见）、``future_commit``（违规: 解决点晚于截止点,
必须剔除）、``missing``（找不到解决点, 如实记缺失）、``unknown``（无法判定,
如截止点不在链上或 git 调用失败）。批量审计给出逐行结论与按状态计数,
调用方必须剔除 ``future_commit`` 行再进入对照实验。
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

from dmsa.errors import DMSAError

VISIBLE = "visible"
FUTURE_COMMIT = "future_commit"
MISSING = "missing"
UNKNOWN = "unknown"


def audit_check(
    cutoff_sha: str | None,
    resolution_sha: str | None,
    *,
    chain: list[str] | None = None,
    repo: Path | None = None,
) -> str:
    """校验单条检查的解决点提交是否在任务截止点以前可见.

    提供链时按链序判定（链内同时有截止点与解决点才可判）; 否则提供仓库
    路径时按 git 祖先关系判定。两者都不提供、或按链判但截止点不在链上,
    返回 ``unknown``; 解决点缺失返回 ``missing``。
    """
    if not resolution_sha:
        return MISSING
    if not cutoff_sha:
        return UNKNOWN
    if chain is not None:
        if cutoff_sha not in chain or resolution_sha not in chain:
            return UNKNOWN
        return VISIBLE if chain.index(resolution_sha) <= chain.index(cutoff_sha) else FUTURE_COMMIT
    if repo is not None:
        return git_is_ancestor(repo, resolution_sha, cutoff_sha)
    return UNKNOWN


def git_is_ancestor(repo: Path, ancestor_sha: str, descendant_sha: str) -> str:
    """按 git 祖先关系判定可见性: 解决点是截止点的祖先才可见.

    git 不可用或提交不存在时返回 ``unknown``, 不猜测。
    """
    result = subprocess.run(
        [
            "git",
            "-C",
            str(repo),
            "merge-base",
            "--is-ancestor",
            ancestor_sha,
            descendant_sha,
        ],
        capture_output=True,
        text=True,
        timeout=30,
        shell=False,
        check=False,
    )
    if result.returncode == 0:
        return VISIBLE
    if result.returncode == 1:
        return FUTURE_COMMIT
    raise DMSAError(f"git ancestry check failed: {result.stderr.strip()[:200]}")


def audit_plan(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """批量审计对照计划里的每条检查, 返回逐行结论与按状态计数.

    ``rows`` 每行至少带 ``check``、``cutoff``、``resolution``, 可选 ``chain``
    与 ``repo``。违反可见性的 ``future_commit`` 行单独列出, 调用方必须先剔除。
    """
    report: list[dict[str, Any]] = []
    counts = {VISIBLE: 0, FUTURE_COMMIT: 0, MISSING: 0, UNKNOWN: 0}
    for row in rows:
        status = audit_check(
            row.get("cutoff"),
            row.get("resolution"),
            chain=row.get("chain"),
            repo=row.get("repo"),
        )
        counts[status] += 1
        report.append({"check": str(row.get("check")), "status": status})
    return {
        "n_checks": len(report),
        "counts": counts,
        "future_commit_checks": [r["check"] for r in report if r["status"] == FUTURE_COMMIT],
        "missing_checks": [r["check"] for r in report if r["status"] == MISSING],
        "rows": report,
    }
