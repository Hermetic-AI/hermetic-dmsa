"""跨实验目录真实测试轨迹的测试（goal 提示词: 3 仓 × 3 题数据集）.

验收: 按仓配额选题且不按结果挑题; 检出缺失与超时都如实记原因而不是悄悄少题;
合并后的计数等于各组之和; 永远不发布经验卡（不传数据库）。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest

from benchmarks.coding import real_trajectories_labs as rtl
from benchmarks.coding.pilot_arms import PilotError


def item(repo: str, task: str) -> dict[str, Any]:
    """一条计划题（只用到仓与目标提交）。"""
    return {"case": {"repo": repo, "task": task}}


PLAN = [item("a", "t1" * 12), item("a", "t2" * 12), item("b", "t3" * 12), item("c", "t4" * 12)]


def _lab(base: Path, name: str, *repos: str) -> Path:
    """造一个只带指定仓检出的实验目录。"""
    lab = base / name
    for repo in repos:
        (lab / "sources" / repo / ".git").mkdir(parents=True)
    return lab


def _plan_file(tmp_path: Path, items: list[dict[str, Any]]) -> Path:
    path = tmp_path / "plan.json"
    path.write_text(json.dumps({"items": items}), encoding="utf8")
    return path


def _payload(tasks: list[dict[str, Any]]) -> dict[str, Any]:
    """run_plan 的最小返回形状。"""
    checks = [check for task in tasks for check in task.get("checks", [])]
    return {
        "counts": {
            "n_tasks_attempted": len(tasks),
            "n_checks_run": len(checks),
            "n_pre_fail_post_pass": sum(task.get("pre_fail_post_pass", 0) for task in tasks),
        },
        "tasks": tasks,
    }


def test_select_takes_first_n_per_repo_and_rejects_zero_quota() -> None:
    """正常 / 边界 / 异常: 每仓前 N 道、可按仓过滤、配额大于现有数量时不凑数、配额 0 拒绝。"""
    assert [row["case"]["task"] for row in rtl.select(PLAN, per_repo=1)] == [
        PLAN[0]["case"]["task"],
        PLAN[2]["case"]["task"],
        PLAN[3]["case"]["task"],
    ]
    only_b = rtl.select(PLAN, per_repo=3, repos=["b", "zzz"])
    assert [row["case"]["task"] for row in only_b] == [PLAN[2]["case"]["task"]]
    assert len(rtl.select(PLAN, per_repo=9)) == 4  # 配额再大也只有现有的题
    assert rtl.select([], per_repo=3) == []
    with pytest.raises(PilotError, match="per-repo quota"):
        rtl.select(PLAN, per_repo=0)


def test_run_groups_by_lab_merges_counts_and_never_publishes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """正常路径: 选题按实验目录分组交给同一个 run_plan, 计数是各组之和, 不传数据库。"""
    labs = [_lab(tmp_path, "one", "a"), _lab(tmp_path, "two", "b")]
    seen: list[dict[str, Any]] = []

    def fake(plan_path: Path, lab: Path, *, max_tasks: int, minutes: float, db_path: Any) -> dict:
        items = json.loads(plan_path.read_text("utf8"))["items"]
        seen.append({"lab": lab.name, "repos": [i["case"]["repo"] for i in items], "db": db_path})
        return _payload(
            [
                {
                    "repo": i["case"]["repo"],
                    "task": i["case"]["task"][:12],
                    "checks": [{}, {}],
                    "pre_fail_post_pass": 1,
                }
                for i in items
            ]
        )

    monkeypatch.setattr(rtl, "run_plan", fake)
    payload = rtl.run(_plan_file(tmp_path, PLAN), labs, per_repo=2, minutes=5)
    assert sorted(row["lab"] for row in seen) == ["one", "two"]
    assert all(row["db"] is None for row in seen)
    assert payload["counts"]["n_tasks_attempted"] == 3
    assert payload["counts"]["n_pre_fail_post_pass"] == 3
    assert payload["by_repo"] == {
        "a": {"tasks": 2, "checks": 4, "pre_fail_post_pass": 2},
        "b": {"tasks": 1, "checks": 2, "pre_fail_post_pass": 1},
        "c": {"tasks": 1, "checks": 0, "pre_fail_post_pass": 0},
    }
    missing = [task for task in payload["tasks"] if task.get("skipped")]
    assert missing == [{"repo": "c", "task": "t4" * 6, "skipped": "repo checkout missing on disk"}]
    assert payload["official_score"] is None


def test_run_reports_tasks_the_time_budget_did_not_reach(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """边界条件: 时间预算用尽后没轮到的题记 time_budget; 空选题拒绝运行。"""
    labs = [_lab(tmp_path, "one", "a"), _lab(tmp_path, "two", "b")]
    clock = {"now": 0.0}
    monkeypatch.setattr(rtl.time, "monotonic", lambda: clock["now"])

    def fake(plan_path: Path, lab: Path, *, max_tasks: int, minutes: float, db_path: Any) -> dict:
        clock["now"] += 1000.0  # 这一组建模跑完之后, 硬时间预算已经用尽
        first = json.loads(plan_path.read_text("utf8"))["items"][0]
        return _payload(
            [{"repo": first["case"]["repo"], "task": first["case"]["task"][:12], "checks": []}]
        )

    monkeypatch.setattr(rtl, "run_plan", fake)
    payload = rtl.run(_plan_file(tmp_path, PLAN), labs, per_repo=2, minutes=1)
    skipped = {
        (task["repo"], task["task"][:4]): task["skipped"]
        for task in payload["tasks"]
        if "skipped" in task
    }
    assert skipped[("c", "t4t4")] == "repo checkout missing on disk"
    assert {reason for (repo, _), reason in skipped.items() if repo != "c"} == {"time_budget"}
    assert (
        sum(1 for task in payload["tasks"] if "checks" in task) == 1
    )  # 只有第一组的第一题真的跑了
    with pytest.raises(PilotError, match="selection is empty"):
        rtl.run(_plan_file(tmp_path, PLAN), labs, per_repo=2, repos=["zzz"], minutes=1)


def test_main_refuses_to_overwrite(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """异常路径: 结果文件已存在时拒绝覆盖。"""
    output = tmp_path / "out.json"
    output.write_text("{}", encoding="utf8")
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "real_trajectories_labs",
            "--plan",
            str(tmp_path / "plan.json"),
            "--lab",
            str(tmp_path),
            "--output",
            str(output),
        ],
    )
    with pytest.raises(PilotError, match="refuse to overwrite"):
        rtl.main()
