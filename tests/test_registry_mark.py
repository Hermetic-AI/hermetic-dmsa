"""登记表标记已查看的测试（预试验收尾步骤）.

验收: 计划里的每道题都进登记、时间缺省取当前时刻且显式时间可用、空计划拒绝、
未知题如实报错、重复标记幂等（时间不回退）。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from benchmarks.coding.registry_mark import mark_plan_viewed
from benchmarks.coding.task_registry import TaskRecord, TaskRegistry, TaskRegistryError


def _registry(tmp_path: Path, tasks: list[tuple[str, str]]) -> Path:
    """造一份含指定题的登记表。"""
    path = tmp_path / "registry.json"
    registry = TaskRegistry(path)
    registry.register(
        TaskRecord(
            repo_family=repo,
            repo=repo,
            task_id=task,
            parent_revision="p" * 40,
            target_revision=task,
            question_family="f",
            patch_digest="d" * 16,
        )
        for repo, task in tasks
    )
    return path


def _plan(tmp_path: Path, tasks: list[tuple[str, str]]) -> Path:
    """造一份引用这些题的冻结计划。"""
    path = tmp_path / "plan.json"
    path.write_text(
        json.dumps({"items": [{"case": {"repo": repo, "task": task}} for repo, task in tasks]}),
        encoding="utf8",
    )
    return path


TASKS = [("demo", "t" * 40), ("demo", "u" * 40)]


def test_marks_every_plan_task_viewed_with_explicit_time(tmp_path: Path) -> None:
    """正常路径: 每道题都有 first_result_at, 用途不动; 显式时间原样落库。"""
    registry = _registry(tmp_path, TASKS)
    rows = mark_plan_viewed(_plan(tmp_path, TASKS), registry, at="2026-12-14T00:00:00")
    assert [row["task"] for row in rows] == [task for _, task in TASKS]
    assert all(row["first_result_at"] == "2026-12-14T00:00:00" for row in rows)
    assert all(row["purpose"] == "development" for row in rows)
    stored = TaskRegistry(registry)
    assert all(stored.get(repo, task).viewed() for repo, task in TASKS)


def test_defaults_to_now_and_is_idempotent(tmp_path: Path) -> None:
    """正常 / 边界: 缺省取当前时刻; 同一轮重跑幂等, 时间不回退。"""
    registry = _registry(tmp_path, TASKS[:1])
    first = mark_plan_viewed(_plan(tmp_path, TASKS[:1]), registry)[0]
    second = mark_plan_viewed(_plan(tmp_path, TASKS[:1]), registry, at="2999-01-01T00:00:00")[0]
    assert first["first_result_at"] is not None
    assert second["first_result_at"] == "2999-01-01T00:00:00"  # 只接受不早于旧值的时间
    with pytest.raises(TaskRegistryError):
        mark_plan_viewed(_plan(tmp_path, TASKS[:1]), registry, at="2000-01-01T00:00:00")


def test_refuses_empty_plan_and_unknown_tasks(tmp_path: Path) -> None:
    """异常路径: 空计划拒绝标记; 计划里有登记表没有的题时如实报错, 不静默跳过。"""
    registry = _registry(tmp_path, TASKS[:1])
    empty = tmp_path / "empty.json"
    empty.write_text('{"items": []}', encoding="utf8")
    with pytest.raises(TaskRegistryError, match="refuse to mark nothing"):
        mark_plan_viewed(empty, registry)
    with pytest.raises(TaskRegistryError, match="unknown task"):
        mark_plan_viewed(_plan(tmp_path, TASKS), registry)  # 第二道题没登记


def test_main_prints_one_line_per_task(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    """正常路径: 入口逐题打印登记结果。"""
    registry = _registry(tmp_path, TASKS)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "registry_mark",
            "--plan",
            str(_plan(tmp_path, TASKS)),
            "--registry",
            str(registry),
            "--at",
            "2026-12-14T01:02:03",
        ],
    )
    from benchmarks.coding import registry_mark

    registry_mark.main()
    out = capsys.readouterr().out
    assert out.count("first_result_at=2026-12-14T01:02:03") == 2
