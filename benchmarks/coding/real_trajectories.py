"""真实测试轨迹数据集构建（goal 提示词 P0-C; 方案 §2.2 的「真实测试轨迹」）.

冻结计划里的「自然提交历史」只有标题与代码差异, 没有工具回执, 因此判别、
条件分支、历史链这些机制在真实语料上可触发数为 0。本模块从冻结计划出发,
在截止点父版本的隔离检出里, 用**任务时代**的测试文件（判分侧专用）对每个检查
节点分别跑「旧源码」和「应用参考修复后的源码」, 记录同一检查的复测对。

纪律: 解决点提交必须在截止点以前可见（``cutoff_visibility``）——参考修复本身
是截止点之后的提交, **future_commit 题一律不发布经验卡**, 只产出评测侧测量行;
记忆侧材料需要截止点以前可见的修复对（双相位构造器的工作, 另行扩展）。
测试文件改动由判分侧消费、单独计数排除, 不进补丁、不进记忆; 环境异常
（exit 2）按 ``old_tests`` 口径单独记账, 不当成反例; 硬时间预算（``--minutes``）
在每步之间检查, 超时即停并如实记录。全部数字是本地代理指标, ``official_score``
恒为 null。
"""

from __future__ import annotations

import argparse
import json
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

from benchmarks.coding.cutoff_visibility import audit_check
from benchmarks.coding.public_cases import checkout, git, independent_tests
from dmsa.errors import DMSAError
from dmsa.memory import CodingMemory, SourceMessage
from dmsa.observability.logging import get_logger

LOG = get_logger(__name__)

MAX_CHECKS_PER_TASK = 6
EXIT_PASS, EXIT_FAIL, EXIT_ENVIRONMENT = 0, 1, 2


def plan_items(plan_path: Path, lab: Path) -> list[dict[str, Any]]:
    """读冻结计划并解析仓库路径; 缺检出的题标记 available=False 由调用方跳过."""
    plan = json.loads(plan_path.read_text("utf8"))
    items: list[dict[str, Any]] = []
    for item in plan.get("items") or []:
        case = item.get("case") or {}
        repo = lab / "sources" / str(case.get("repo"))
        items.append(
            {
                "item": item,
                "case": case,
                "repo": repo,
                "available": (repo / ".git").exists(),
            }
        )
    return items


def gold_source_patch(repo: Path, revision: str, task: str) -> str:
    """参考修复的**源码**补丁: 测试文件改动排除（判分用截止点时代的测试）."""
    files = git(repo, "diff", "--name-only", revision, task).decode("utf8").splitlines()
    source = [
        name
        for name in files
        if name and "tests" not in Path(name).parts[:-1]
    ]
    if not source:
        return ""
    return git(repo, "diff", "--no-color", revision, task, "--", *source).decode(
        "utf8", "replace"
    )


def apply_patch(root: Path, patch_text: str) -> bool:
    """在隔离检出（非 git 仓）里应用补丁; 失败如实返回 False, 不猜."""
    patch_file = root.parent / "gold.patch"
    patch_file.write_text(patch_text, encoding="utf8")
    run = subprocess.run(
        ["git", "apply", "--whitespace=nowarn", str(patch_file)],
        cwd=root,
        capture_output=True,
        timeout=60,
        check=False,
    )
    return run.returncode == 0

def classify_exit(exit_code: int | None) -> str:
    """检查回执三分类: 通过 / 失败 / 环境异常（old_tests 口径）."""
    if exit_code == EXIT_PASS:
        return "passed"
    if exit_code == EXIT_FAIL:
        return "failed"
    return "environment_error"


def run_task(
    case: dict[str, Any],
    repo: Path,
    memory: CodingMemory | None,
    *,
    deadline: float,
) -> dict[str, Any]:
    """对一道题跑「旧源码 vs 修复后源码」的逐检查对照并按需发布经验卡.

    Y 的口径: 用**任务时代**的测试文件（来自 fix 提交, 判分侧专用、不进记忆）
    分别跑旧源码与新源码 —— 新测试在旧代码上失败、修复后通过, 才是同一检查的
    复测对。**发布纪律**: 参考修复是截止点之后的提交（``future_commit``）,
    绝不写进记忆 —— 经验卡只在 ``cutoff_visibility == visible`` 时发布; 本模块
    对 ``future_commit`` 题只产出测量行（判分/评测侧消费）, 记忆侧材料需要
    截止点以前真实可见的修复对（双相位构造器的工作, 另行扩展）。
    """
    revision, task = str(case["revision"]), str(case["task"])
    nodes = [str(node) for node in (case.get("nodes") or [])][:MAX_CHECKS_PER_TASK]
    visibility = audit_check(revision, task, repo=repo)
    report: dict[str, Any] = {
        "repo": str(case.get("repo")),
        "task": task[:12],
        "cutoff_visibility": visibility,
        "checks": [],
        "patch_chars": 0,
        "published_cards": 0,
        "published_evidence_fields": 0,
    }
    patch = gold_source_patch(repo, revision, task)
    report["patch_chars"] = len(patch)
    with tempfile.TemporaryDirectory() as tmp:
        root_original, root_patched = Path(tmp) / "orig", Path(tmp) / "fixed"
        checkout(repo, revision, root_original)
        applied = None
        if patch:
            checkout(repo, revision, root_patched)
            applied = apply_patch(root_patched, patch)
        receipts: list[str] = []
        for node in nodes:
            if time.monotonic() >= deadline:
                report["stopped_reason"] = "time_budget"
                break
            # 判分侧: 测试文件取自 fix 提交（新测试）; 旧源码上红、修复后绿才成对
            exit_original = independent_tests(repo, task, root_original, [node])[0]
            exit_patched: int | None = None
            if patch and applied:
                exit_patched = independent_tests(repo, task, root_patched, [node])[0]
            report["checks"].append(
                {
                    "node": node,
                    "y_original": classify_exit(exit_original),
                    "y_patched": None if exit_patched is None else classify_exit(exit_patched),
                }
            )
            receipts.append(
                f"pytest {node} "
                f"{'PASSED' if exit_patched == EXIT_PASS else 'FAILED or not run'}"
            )
        if (
            memory is not None
            and visibility == "visible"
            and patch
            and any(check["y_patched"] == "passed" for check in report["checks"])
        ):
            request = f"traj-{task[:12]}"
            query = str(case.get("query") or (nodes[0] if nodes else "checks"))
            memory.add(
                request,
                "traj",
                request,
                [
                    SourceMessage("user", query),
                    SourceMessage("assistant", patch),
                    SourceMessage("tool", "\n".join(receipts)),
                ],
            )
            db = memory.store.db
            report["published_cards"] = int(
                db.execute(
                    "SELECT COUNT(*) FROM chunks WHERE user_id='traj' AND request_id=? "
                    "AND role='episode'",
                    (request,),
                ).fetchone()[0]
            )
            report["published_evidence_fields"] = int(
                db.execute(
                    "SELECT COUNT(*) FROM evidence_fields WHERE user_id='traj' AND card IN "
                    "(SELECT id FROM chunks WHERE user_id='traj' AND request_id=?)",
                    (request,),
                ).fetchone()[0]
            )
    report["pre_fail_post_pass"] = sum(
        1
        for check in report["checks"]
        if check["y_original"] == "failed" and check["y_patched"] == "passed"
    )
    return report


def run_plan(
    plan_path: Path,
    lab: Path,
    *,
    max_tasks: int,
    minutes: float,
    db_path: Path | None,
) -> dict[str, Any]:
    """按计划批量构建; 硬时间预算与任务数上限都是硬停机."""
    deadline = time.monotonic() + minutes * 60
    memory: CodingMemory | None = None
    if db_path is not None:
        db_path.parent.mkdir(parents=True, exist_ok=True)
        memory = CodingMemory(db_path)
    tasks: list[dict[str, Any]] = []
    try:
        for entry in plan_items(plan_path, lab):
            if len(tasks) >= max_tasks or time.monotonic() >= deadline:
                break
            if not entry["available"]:
                tasks.append(
                    {
                        "repo": str(entry["case"].get("repo")),
                        "task": str(entry["case"].get("task"))[:12],
                        "skipped": "repo checkout missing on disk",
                    }
                )
                continue
            try:
                tasks.append(
                    run_task(
                        entry["case"],
                        entry["repo"],
                        memory,
                        deadline=deadline,
                    )
                )
            except DMSAError as exc:
                tasks.append(
                    {
                        "repo": str(entry["case"].get("repo")),
                        "task": str(entry["case"].get("task"))[:12],
                        "skipped": f"DMSAError: {exc}",
                    }
                )
    finally:
        if memory is not None:
            memory.close()
    checks = [check for task in tasks for check in task.get("checks", [])]
    counts = {
        "n_tasks_attempted": sum(1 for task in tasks if "checks" in task),
        "n_tasks_skipped": sum(1 for task in tasks if "skipped" in task),
        "n_checks_run": len(checks),
        "n_pre_fail_post_pass": sum(task.get("pre_fail_post_pass", 0) for task in tasks),
        "n_environment_original": sum(
            1 for check in checks if check["y_original"] == "environment_error"
        ),
        "n_visible": sum(1 for task in tasks if task.get("cutoff_visibility") == "visible"),
        "n_future_commit": sum(
            1 for task in tasks if task.get("cutoff_visibility") == "future_commit"
        ),
        "n_published_cards": sum(task.get("published_cards", 0) for task in tasks),
        "n_published_evidence_fields": sum(
            task.get("published_evidence_fields", 0) for task in tasks
        ),
    }
    return {
        "official_score": None,
        "purpose": "真实测试轨迹数据集（方案 §2.2）: 截止点前真实检查回执",
        "plan": plan_path.name,
        "lab": str(lab),
        "counts": counts,
        "tasks": tasks,
        "caveats": (
            "Y 用任务时代的测试文件跑旧源码与修复后源码（判分侧专用, 不进记忆）; "
            "future_commit 题一律不发布经验卡; 环境异常不当成反例; 本地代理指标。"
        ),
    }


def main() -> None:
    """按命令行构建真实测试轨迹并落盘。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--lab", type=Path, required=True, help="含 sources/<repo> 检出的实验目录")
    parser.add_argument("--max-tasks", type=int, default=3)
    parser.add_argument("--minutes", type=float, default=30.0)
    parser.add_argument("--db", type=Path, default=None, help="给定则把轨迹发布进该 CodingMemory")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    payload = run_plan(
        args.plan,
        args.lab,
        max_tasks=args.max_tasks,
        minutes=args.minutes,
        db_path=args.db,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
    )
    LOG.info("real trajectories written", output=str(args.output), counts=payload["counts"])


if __name__ == "__main__":
    main()
