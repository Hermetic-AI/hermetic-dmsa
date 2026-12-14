"""把既有冻结计划与已跑实验回填进跨轮任务登记表（方案 §2.3）.

为什么需要回填: 8 份计划共 198 行记录按 (repo, revision, noise) 只去掉 64 行
完全重复, 33 道留出题里至少 14 道已有解题实验记录 —— 这些题不能再充当新策略
的首次盲验. 本脚本把 ``switch-replay-real`` 的冻结计划逐题登记, 并把三份已跑
实验（``public-frozen-fresh``、``independent-cohort``、``cattrs-cohort``）里出现过的
(repo, task) 标记为已查看结果, 让 :class:`~benchmarks.coding.task_registry.TaskRegistry`
的 ``blind_candidates`` 在下一次盲验前自动排除它们.

只读冻结输入, 只写 ``--output`` 指定的新登记表文件, 不改动任何已有结果.

如实边界: ``first_result_at`` 是本轮核验能确认的查看时间下界（取自结果文件
后缀日期）, 不是最早解题时间; 计划清单不带补丁正文, ``patch_digest`` 以目标
提交为代理, 近重复判定等价于同仓同目标提交.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

from benchmarks.coding.switch_replay_real import load_items
from benchmarks.coding.task_registry import (
    PURPOSE_CANDIDATE,
    PURPOSE_DEVELOPMENT,
    TaskRecord,
    TaskRegistry,
)

RESULT_FILES = (
    "public-frozen-fresh",
    "independent-cohort",
    "cattrs-cohort",
)
# 这三份结果文件名不带日期后缀; 1208 开发记录（docs/note/dev-status-eval-and-next-steps-1208.md）
# 是本轮核验能确认的最早评测轮次, 作为查看时间下界使用.
DEFAULT_VIEWED_DATE = "2026-12-08"
_DATE_SUFFIX = re.compile(r"-(\d{4})-(\d{2})-(\d{2})(?:\.json)?$")
RESULTS_DIR = Path(__file__).resolve().parents[1] / "results"


def plan_records(entries: list[dict[str, Any]]) -> list[TaskRecord]:
    """把 load_items 的合并条目转成登记记录, 按 (repo, task) 去重."""
    records: dict[tuple[str, str], TaskRecord] = {}
    for entry in entries:
        case = entry["case"]
        key = (str(case["repo"]), str(case["task"]))
        if key in records:
            continue
        split = str(case.get("split") or "dev")
        records[key] = TaskRecord(
            repo_family=str(case["repo"]),
            repo=str(case["repo"]),
            task_id=str(case["task"]),
            parent_revision="",
            target_revision=str(case["revision"]),
            question_family=" ".join(str(case["query"]).lower().split())[:120],
            patch_digest=str(case["revision"]),
            purpose=PURPOSE_CANDIDATE if split == "holdout" else PURPOSE_DEVELOPMENT,
            notes={"kinds": str(case.get("kind") or "")},
        )
    return sorted(records.values(), key=lambda r: r.key)


def viewed_tasks(
    results_dir: Path,
    names: tuple[str, ...] = RESULT_FILES,
    default_date: str = DEFAULT_VIEWED_DATE,
) -> dict[tuple[str, str], str]:
    """从已跑实验结果收集 (repo, task) → 查看日期.

    文件名带 ``-YYYY-MM-DD`` 后缀时用后缀日期; 不带时用 ``default_date``
    （文档记载的核验轮次, 是查看时间下界而非最早解题时间）.
    """
    viewed: dict[tuple[str, str], str] = {}
    for name in names:
        match = _DATE_SUFFIX.search(name)
        date = (
            f"{match.group(1)}-{match.group(2)}-{match.group(3)}"
            if match
            else default_date
        )
        path = results_dir / f"{name}.json"
        if not path.is_file():
            continue
        payload = json.loads(path.read_text(encoding="utf8"))
        for row in payload.get("rows", []):
            key = (str(row.get("repo")), str(row.get("task")))
            if key[0] and key[1]:
                viewed.setdefault(key, date)
    return viewed


def backfill(
    registry: TaskRegistry, records: list[TaskRecord], viewed: dict[tuple[str, str], str]
) -> dict[str, int]:
    """登记计划任务并标记已查看, 返回计数摘要."""
    registered = registry.register(records)
    marked = 0
    for record in records:
        date = viewed.get(record.key)
        if date is None:
            continue
        registry.mark_viewed(record.repo, record.task_id, date)
        marked += 1
    return {
        "registered": registered,
        "viewed_marked": marked,
        "candidates": sum(1 for r in records if r.purpose == PURPOSE_CANDIDATE),
        "development": sum(1 for r in records if r.purpose == PURPOSE_DEVELOPMENT),
    }


def main() -> None:
    """命令行入口: 读取冻结计划与实验结果, 写出登记表文件."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lab", type=Path, default=Path("../.experiments/goal-independent"))
    parser.add_argument("--results", type=Path, default=RESULTS_DIR)
    parser.add_argument("--plan-index", default="switch-replay-real-1208")
    parser.add_argument("--output", type=Path, default=RESULTS_DIR / "task-registry.json")
    args = parser.parse_args()
    index = json.loads((args.results / f"{args.plan_index}.json").read_text(encoding="utf8"))
    plan_files = index["corpus"]["plan_files"]
    entries = load_items([args.lab / name for name in plan_files])
    records = plan_records(entries)
    viewed = viewed_tasks(args.results)
    summary = backfill(TaskRegistry(args.output), records, viewed)
    summary["plan_entries_merged"] = len(entries)
    summary["output"] = str(args.output)
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    main()
