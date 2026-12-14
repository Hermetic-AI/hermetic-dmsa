"""跨实验目录的真实测试轨迹（goal 提示词: 「3 仓 × 3 题」的完整数据集）.

:mod:`benchmarks.coding.real_trajectories` 一次只读一个实验目录、按计划顺序取前几道题;
预试验的冻结计划横跨多个实验目录, 仓也不止一个。本模块按仓配额选题（计划顺序里每个仓
的前 N 道, **不按结果挑题**）, 把选题按实验目录分组后逐组调用同一个 ``run_plan``, 合并
测量行。只产出评测侧测量行, 不发布经验卡（不传数据库: 参考修复是截止点之后的提交）。
硬时间预算在组与组之间结算, 超时后没轮到的题如实记 ``time_budget``。
全部确定性, ``official_score`` 恒为 null。
"""

from __future__ import annotations

import argparse
import json
import tempfile
import time
from collections import Counter
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from benchmarks.coding.pilot_arms import PilotError
from benchmarks.coding.real_trajectories import run_plan
from dmsa.observability.logging import get_logger

LOG = get_logger(__name__)


def select(
    items: Sequence[dict[str, Any]], *, per_repo: int, repos: Sequence[str] | None = None
) -> list[dict[str, Any]]:
    """按仓配额选题: 计划顺序里每个仓的前 N 道; 配额小于 1 直接拒绝。"""
    if per_repo < 1:
        raise PilotError(f"per-repo quota must be >= 1, got {per_repo}")
    wanted = set(repos) if repos is not None else None
    taken: dict[str, int] = {}
    picked: list[dict[str, Any]] = []
    for item in items:
        repo = str((item.get("case") or {}).get("repo"))
        if (wanted is not None and repo not in wanted) or taken.get(repo, 0) >= per_repo:
            continue
        taken[repo] = taken.get(repo, 0) + 1
        picked.append(item)
    return picked


def _lab_of(repo: str, labs: Sequence[Path]) -> Path | None:
    """第一个带着该仓检出的实验目录; 都没有返回 None, 不猜路径。"""
    return next((lab for lab in labs if (lab / "sources" / repo / ".git").exists()), None)


def _skipped(item: dict[str, Any], reason: str) -> dict[str, Any]:
    """一道没跑成的题的占位行, 写明原因。"""
    case = item.get("case") or {}
    return {"repo": str(case.get("repo")), "task": str(case.get("task"))[:12], "skipped": reason}


def run(
    plan_path: Path,
    labs: Sequence[Path],
    *,
    per_repo: int,
    repos: Sequence[str] | None = None,
    minutes: float,
) -> dict[str, Any]:
    """按仓配额选题并跨实验目录构建测量行; 空选题拒绝运行。"""
    plan = json.loads(plan_path.read_text("utf8"))
    items = select(plan.get("items") or [], per_repo=per_repo, repos=repos)
    if not items:
        raise PilotError("selection is empty: no plan item matches the repos / quota")
    grouped: dict[Path, list[dict[str, Any]]] = {}
    tasks: list[dict[str, Any]] = []
    for item in items:
        lab = _lab_of(str(item["case"]["repo"]), labs)
        if lab is None:
            tasks.append(_skipped(item, "repo checkout missing on disk"))
        else:
            grouped.setdefault(lab, []).append(item)
    counts: Counter[str] = Counter()
    deadline = time.monotonic() + minutes * 60
    with tempfile.TemporaryDirectory() as tmp:
        for index, (lab, subset) in enumerate(sorted(grouped.items(), key=lambda k: str(k[0]))):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                tasks.extend(_skipped(item, "time_budget") for item in subset)
                continue
            subset_plan = Path(tmp) / f"{plan_path.stem}-{index}.json"
            subset_plan.write_text(
                json.dumps({"items": subset}, ensure_ascii=False), encoding="utf8"
            )
            payload = run_plan(
                subset_plan, lab, max_tasks=len(subset), minutes=remaining / 60, db_path=None
            )
            tasks.extend(payload["tasks"])
            counts.update({k: v for k, v in payload["counts"].items() if isinstance(v, int)})
            # run_plan 到了硬时间预算就停, 没轮到的题不会自己出现在结果里 —— 这里补上。
            done = {str(task["task"]) for task in payload["tasks"]}
            tasks.extend(
                _skipped(item, "time_budget")
                for item in subset
                if str(item["case"]["task"])[:12] not in done
            )
    per_repo: dict[str, dict[str, int]] = {}
    for task in tasks:
        row = per_repo.setdefault(
            str(task["repo"]), {"tasks": 0, "checks": 0, "pre_fail_post_pass": 0}
        )
        row["tasks"] += 1
        row["checks"] += len(task.get("checks", []))
        row["pre_fail_post_pass"] += int(task.get("pre_fail_post_pass", 0))
    return {
        "official_score": None,
        "purpose": "真实测试轨迹数据集（跨实验目录, 按仓配额; 方案 §2.2）",
        "plan": plan_path.name,
        "per_repo_quota": per_repo,
        "selection_rule": "计划顺序里每个仓的前 N 道题; 不按结果挑题",
        "labs": [str(lab) for lab in labs],
        "counts": dict(sorted(counts.items())),
        "by_repo": per_repo,
        "tasks": tasks,
        "caveats": (
            "Y 用任务时代的测试文件跑旧源码与修复后源码（判分侧专用, 不进记忆）; "
            "本入口不发布经验卡; 环境异常不当成反例; 硬时间预算后没轮到的题记 time_budget; "
            "本地代理指标。"
        ),
    }


def main() -> None:
    """按命令行跨实验目录构建测量行并落盘; 结果文件已存在则拒绝覆盖。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--lab", type=Path, action="append", required=True)
    parser.add_argument("--per-repo", type=int, default=3)
    parser.add_argument("--repos", default="", help="逗号分隔的仓名; 缺省取计划里的全部仓")
    parser.add_argument("--minutes", type=float, default=60.0)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        raise PilotError(f"refuse to overwrite existing result: {args.output}")
    payload = run(
        args.plan.resolve(),
        [lab.resolve() for lab in args.lab],
        per_repo=args.per_repo,
        repos=[name for name in args.repos.split(",") if name] or None,
        minutes=args.minutes,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
    )
    LOG.info(
        "multi-lab real trajectories written",
        output=str(args.output),
        counts=payload["counts"],
        by_repo=payload["by_repo"],
    )


if __name__ == "__main__":
    main()
