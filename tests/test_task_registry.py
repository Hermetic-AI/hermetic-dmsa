"""跨轮任务登记表的正常、异常与边界行为测试（方案 §2.3: 重叠题不得误入盲验）.

覆盖: 登记幂等与身份冲突拒绝、近重复补丁排除、已查看/已降级排除、
降级与冻结的资格校验、查看时间单调、落盘往返、计划行重叠审计。
"""

from __future__ import annotations

import pytest

from benchmarks.coding.task_registry import (
    PURPOSE_CANDIDATE,
    PURPOSE_FROZEN,
    TaskRecord,
    TaskRegistry,
    TaskRegistryError,
    check_overlap,
)


def record(repo: str = "humanize", task_id: str = "t1", **overrides: object) -> TaskRecord:
    """构造一条登记记录; 默认身份按仓库与题号派生, 保证彼此互不重复."""
    fields: dict[str, object] = {
        "repo_family": "text-utils",
        "repo": repo,
        "task_id": task_id,
        "parent_revision": f"par-{repo}-{task_id}",
        "target_revision": f"tgt-{repo}-{task_id}",
        "question_family": "fix-typo",
        "patch_digest": f"patch-{repo}-{task_id}",
    }
    fields.update(overrides)
    return TaskRecord(**fields)  # type: ignore[arg-type]


def test_register_and_blind_candidates_pass_fresh_tasks(tmp_path) -> None:
    """正常路径: 未登记、未查看、非近重复的候选全部放行."""
    registry = TaskRegistry(tmp_path / "registry.json")
    registry.register([record(repo="click", task_id="a1")])
    clean, excluded = registry.blind_candidates(
        [record(repo="attrs", task_id="b1"), record(repo="tenacity", task_id="c1")]
    )
    assert [item.task_id for item in clean] == ["b1", "c1"]
    assert excluded == {}


def test_blind_candidates_excludes_by_reason(tmp_path) -> None:
    """正常路径: 已登记、近重复、已查看、已降级各自给出排除原因."""
    registry = TaskRegistry(tmp_path / "registry.json")
    registry.register(
        [
            record(repo="humanize", task_id="reg2"),
            record(repo="humanize", task_id="base1", patch_digest="shared"),
            record(repo="humanize", task_id="base2", parent_revision="p1", target_revision="t1"),
            record(repo="tenacity", task_id="unreg"),
        ]
    )
    registry.demote_to_development("humanize", "reg2", "used for tuning")
    clean, excluded = registry.blind_candidates(
        [
            record(repo="humanize", task_id="reg2"),
            record(repo="humanize", task_id="keep", parent_revision="p1", target_revision="t1"),
            record(repo="humanize", task_id="base1"),
            record(repo="attrs", task_id="other", patch_digest="shared"),
            record(repo="tenacity", task_id="unseen", first_result_at="2026-12-01"),
            record(repo="attrs", task_id="fresh"),
        ]
    )
    assert [item.task_id for item in clean] == ["fresh"]
    assert excluded["already_registered"] == ["humanize/base1"]
    # keep 与 base2 同仓库族且父/目标版本对一致; other 与 base1 同补丁摘要.
    assert excluded["near_duplicate"] == ["humanize/keep", "attrs/other"]
    assert excluded["already_viewed"] == ["tenacity/unseen"]
    assert excluded["demoted"] == ["humanize/reg2"]


def test_conflicting_identity_re_register_rejected(tmp_path) -> None:
    """异常路径: 同一 (repo, task) 再次登记但版本或补丁不同时拒绝, 不静默覆盖."""
    registry = TaskRegistry(tmp_path / "registry.json")
    registry.register([record()])
    with pytest.raises(TaskRegistryError, match="conflicting identity"):
        registry.register([record(target_revision="ccc333")])
    assert registry.register([record()]) == 0  # 同身份幂等


def test_demote_is_permanent_and_unknown_tasks_raise(tmp_path) -> None:
    """异常路径: 降级后用途回到开发题且保留原因; 未知条目操作拒绝."""
    registry = TaskRegistry(tmp_path / "registry.json")
    with pytest.raises(TaskRegistryError, match="unknown task"):
        registry.demote_to_development("ghost", "x", "reason")
    registry.register([record(purpose=PURPOSE_CANDIDATE)])
    demoted = registry.demote_to_development("humanize", "t1", "used for tuning")
    assert demoted.purpose == "development"
    assert demoted.demoted_reason == "used for tuning"
    with pytest.raises(TaskRegistryError, match="not freezable"):
        registry.freeze_candidates([("humanize", "t1")])


def test_freeze_candidates_and_viewed_monotonic(tmp_path) -> None:
    """正常路径: 冻结候选为留出组; 查看时间只能前进."""
    registry = TaskRegistry(tmp_path / "registry.json")
    registry.register([record(purpose=PURPOSE_CANDIDATE)])
    assert registry.freeze_candidates([("humanize", "t1")]) == 1
    assert registry.get("humanize", "t1").purpose == PURPOSE_FROZEN  # type: ignore[union-attr]
    registry.mark_viewed("humanize", "t1", "2026-12-12")
    assert registry.get("humanize", "t1").viewed()  # type: ignore[union-attr]
    with pytest.raises(TaskRegistryError, match="precedes recorded"):
        registry.mark_viewed("humanize", "t1", "2026-12-01")
    assert registry.mark_viewed("humanize", "t1", "2026-12-13") == registry.get(
        "humanize", "t1"
    )


def test_registry_roundtrip_and_overlap_audit(tmp_path) -> None:
    """边界条件: 空表放行一切; 落盘往返保留条目; 计划行按 (repo, task) 求交."""
    path = tmp_path / "registry.json"
    registry = TaskRegistry(path)
    assert registry.blind_candidates([record()])[0]
    registry.register([record(), record(repo="click", task_id="a2")])
    reloaded = TaskRegistry(path)
    assert reloaded.get("humanize", "t1") is not None
    assert reloaded.get("click", "a2") is not None
    previous = [{"repo": "humanize", "task": "t1"}, {"repo": "click", "task": "zz"}]
    current = [{"repo": "humanize", "task": "t1"}, {"repo": "attrs", "task": "b1"}]
    assert check_overlap(previous, current) == [("humanize", "t1")]
