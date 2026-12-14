"""把一次实验消费过的题在登记表里标记已查看（goal 提示词 P1-A 的收尾步骤）.

预试验 / 调参实验跑完, 题就被「看过结果」了——不标记, 下一轮自检的 ``blind`` 口径
还会放它们进首次盲验。本模块从冻结计划逐题调
:meth:`benchmarks.coding.task_registry.TaskRegistry.mark_viewed`, 时间缺省取当前时刻;
未知题按 ``--registry`` 里没有这条如实报错, 不静默跳过。只改 ``first_result_at``
一个字段, 用途与降级原因不动。
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path
from typing import Any

from benchmarks.coding.task_registry import TaskRegistry, TaskRegistryError
from dmsa.observability.logging import get_logger

LOG = get_logger(__name__)


def mark_plan_viewed(
    plan_path: Path, registry_path: Path, *, at: str | None = None
) -> list[dict[str, Any]]:
    """把计划里的每道题标记为已查看; 返回逐题的登记行。

    重复标记不是错误: ``mark_viewed`` 只接受不早于旧值的时间, 同一轮重跑幂等。
    """
    plan: dict[str, Any] = json.loads(plan_path.read_text("utf8"))
    items = plan.get("items") or []
    if not items:
        raise TaskRegistryError(f"{plan_path.name} has no items; refuse to mark nothing")
    registry = TaskRegistry(registry_path)
    stamp = at or datetime.now().isoformat(timespec="seconds")
    rows = []
    for item in items:
        case = item.get("case") or {}
        repo, task = str(case.get("repo")), str(case.get("task"))
        record = registry.mark_viewed(repo, task, stamp)
        rows.append(
            {
                "repo": record.repo_family,
                "task": record.task_id,
                "first_result_at": record.first_result_at,
                "purpose": record.purpose,
            }
        )
    LOG.info(
        "plan tasks marked viewed",
        plan=str(plan_path),
        registry=str(registry_path),
        n=len(rows),
        at=stamp,
    )
    return rows


def main() -> None:
    """按命令行把计划题标记已查看; 逐行打印登记结果。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", type=Path, required=True, help="被消费的冻结计划")
    parser.add_argument("--registry", type=Path, required=True)
    parser.add_argument("--at", default=None, help="查看时间（ISO 格式）; 缺省取当前时刻")
    args = parser.parse_args()
    for row in mark_plan_viewed(args.plan.resolve(), args.registry.resolve(), at=args.at):
        print(f"{row['repo']}/{row['task'][:7]} first_result_at={row['first_result_at']}")


if __name__ == "__main__":
    main()
