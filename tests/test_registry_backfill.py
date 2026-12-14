"""登记表回填脚本的正常、异常与边界行为测试（方案 §2.3）.

覆盖: 计划条目按 (repo, task) 去重、用途按 split 映射、已跑实验标记已查看、
去重幂等、登记后的候选被 blind_candidates 排除。
"""

from __future__ import annotations

import json
from pathlib import Path

from benchmarks.coding.registry_backfill import backfill, plan_records, viewed_tasks
from benchmarks.coding.task_registry import (
    PURPOSE_CANDIDATE,
    PURPOSE_DEVELOPMENT,
    TaskRegistry,
)


def entry(repo: str, task: str, revision: str, split: str, noise: str = "relevant") -> dict:
    """构造一条 load_items 形态的合并条目."""
    return {
        "case": {
            "repo": repo,
            "task": task,
            "revision": revision,
            "query": f"Fix the {repo} bug  ",
            "kind": "bug",
            "split": split,
        },
        "noise": noise,
    }


def test_plan_records_dedupe_and_map_purpose() -> None:
    """正常路径: 同任务的两个噪声条目合并为一条; split 映射用途."""
    records = plan_records(
        [
            entry("cattrs", "t1", "rev1", "dev", "relevant"),
            entry("cattrs", "t1", "rev1", "dev", "noisy"),
            entry("humanize", "t2", "rev2", "holdout", "relevant"),
        ]
    )
    assert len(records) == 2
    by_task = {r.task_id: r for r in records}
    assert by_task["t1"].purpose == PURPOSE_DEVELOPMENT
    assert by_task["t2"].purpose == PURPOSE_CANDIDATE
    assert by_task["t1"].question_family == "fix the cattrs bug"


def test_viewed_tasks_reads_result_files(tmp_path: Path) -> None:
    """正常路径: 结果文件行收集 (repo, task) → 查看日期.

    文件名带日期后缀用后缀; 不带后缀用文档记载的默认核验日期（下界）.
    """
    rows = {"rows": [{"repo": "attrs", "task": "a1"}, {"repo": "boltons", "task": "b1"}]}
    (tmp_path / "independent-cohort-2026-12-08.json").write_text(json.dumps(rows), encoding="utf8")
    (tmp_path / "undated.json").write_text("{}", encoding="utf8")
    (tmp_path / "public-frozen-fresh.json").write_text(
        json.dumps({"rows": [{"repo": "humanize", "task": "h1"}]}), encoding="utf8"
    )
    viewed = viewed_tasks(
        tmp_path,
        ("independent-cohort-2026-12-08", "undated", "public-frozen-fresh"),
    )
    assert viewed == {
        ("attrs", "a1"): "2026-12-08",
        ("boltons", "b1"): "2026-12-08",
        ("humanize", "h1"): "2026-12-08",
    }


def test_backfill_marks_viewed_and_excludes_from_blind(tmp_path: Path) -> None:
    """正常路径: 已跑实验里的留出题被标记查看, blind_candidates 不再放行."""
    registry = TaskRegistry(tmp_path / "registry.json")
    records = plan_records(
        [
            entry("humanize", "t2", "rev2", "holdout"),
            entry("cattrs", "t1", "rev1", "dev"),
        ]
    )
    summary = backfill(registry, records, {("humanize", "t2"): "2026-12-08"})
    assert summary == {
        "registered": 2,
        "viewed_marked": 1,
        "candidates": 1,
        "development": 1,
    }
    stored = registry.get("humanize", "t2")
    assert stored is not None
    assert stored.viewed()
    clean, excluded = registry.blind_candidates(
        plan_records([entry("humanize", "t2", "rev2", "holdout")])
    )
    assert clean == []
    assert excluded == {"already_viewed": ["humanize/t2"]}
    # 已登记的 dev 题同样被 already_registered 排除, 近重复(同仓同目标提交)也不放行.
    clean, excluded = registry.blind_candidates(
        plan_records([entry("cattrs", "t3", "rev1", "holdout")])
    )
    assert clean == []
    assert excluded == {"near_duplicate": ["cattrs/t3"]}


def test_backfill_is_idempotent(tmp_path: Path) -> None:
    """边界条件: 重复回填不新增条目; 查看时间按单调语义只能前进."""
    registry = TaskRegistry(tmp_path / "registry.json")
    records = plan_records([entry("cattrs", "t1", "rev1", "dev")])
    backfill(registry, records, {("cattrs", "t1"): "2026-12-08"})
    summary = backfill(registry, records, {("cattrs", "t1"): "2026-12-09"})
    assert summary["registered"] == 0
    assert summary["viewed_marked"] == 1
    stored = registry.get("cattrs", "t1")
    assert stored is not None
    assert stored.first_result_at == "2026-12-09"  # 单调更新, 不回退到更早值
