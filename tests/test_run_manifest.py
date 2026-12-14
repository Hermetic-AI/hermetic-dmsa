"""统一运行清单与逐题结果校验的测试（方案 §5.3）.

覆盖: 清单头与逐题行的字段契约、独立试验与缓存重复的记账、重复行拒绝、
字段覆盖率、JSON 往返。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from benchmarks.run_manifest import FIELD_GROUPS, ManifestError, RunManifest

HEADER = {
    "run_id": "run-001",
    "protocol_version": "v1",
    "code_digest": "abc123",
    "dirty_tree_digest": "dirty",
    "dataset_digest": "data123",
    "split_version": "split-1",
}


def row(arm: str = "baseline", prompt: str = "p1", **overrides: object) -> dict:
    """构造一行合法的逐题结果, 允许逐字段覆盖."""
    fields: dict[str, object] = {
        "repo_family": "click",
        "task_id": "t1",
        "revision": "rev1",
        "cutoff": "2026-01-01",
        "noise": "relevant",
        "seed": 1,
        "solver_digest": "solver1",
        "test_hash": "tests1",
        "arm": arm,
        "source_ids": ["s1"],
        "evidence_hash": "ehash1",
        "pre_pack_hash": "pre1",
        "visible_hash": "vis1",
        "prompt_hash": prompt,
        "valid_at": "2026-01-01",
        "known_at": "2026-01-02",
        "eligible": True,
        "triggered": True,
        "tool_action": "read",
        "judge_version": "j1",
        "status": "target_pass",
        "target_exit": 0,
        "guard_status": "protected",
        "old_exit": 0,
        "input_tokens": 100,
        "output_tokens": 20,
        "maintenance_tokens": 0,
        "add_ms": 1,
        "search_ms": 2,
        "total_ms": 3,
        "cache_hit": False,
    }
    fields.update(overrides)
    return fields


def test_header_and_rows_validate() -> None:
    """正常路径: 合法头与逐题行通过校验, 汇总给出独立试验数."""
    manifest = RunManifest(header=HEADER)
    verdict = manifest.add_row(row())
    assert verdict == "independent"
    manifest.add_row(row(arm="candidate", prompt="p2"))
    summary = manifest.summary()
    assert summary["n_rows"] == 2
    assert summary["independent_trials"] == 2
    assert summary["cache_hit_repeats"] == 0
    assert summary["by_arm"] == {"baseline": 1, "candidate": 1}


def test_header_missing_field_rejected() -> None:
    """异常路径: 清单头缺运行组字段时拒绝."""
    broken = dict(HEADER)
    del broken["dataset_digest"]
    with pytest.raises(ManifestError, match="dataset_digest"):
        RunManifest(header=broken)


def test_row_missing_field_rejected_with_field_list() -> None:
    """异常路径: 逐题行缺字段时拒绝并列出缺失字段."""
    manifest = RunManifest(header=HEADER)
    broken = row()
    del broken["evidence_hash"]
    with pytest.raises(ManifestError, match="evidence_hash"):
        manifest.add_row(broken)


def test_cache_hit_and_same_prompt_not_independent() -> None:
    """边界条件（方案 §5.3）: 缓存命中与相同提示标记为重复, 不算独立试验."""
    manifest = RunManifest(header=HEADER)
    assert manifest.add_row(row(prompt="p1")) == "independent"
    assert manifest.add_row(row(prompt="p1", cache_hit=True)) == "cache_hit_repeat"
    assert manifest.add_row(row(prompt="p1")) == "cache_hit_repeat"
    # 不同配对键下相同提示哈希是各自的首次出现, 仍算独立.
    assert manifest.add_row(row(task_id="t2", prompt="p1")) == "independent"
    assert manifest.summary()["independent_trials"] == 2
    assert manifest.summary()["cache_hit_repeats"] == 2


def test_exact_duplicate_row_is_marked_not_counted() -> None:
    """边界条件（方案 §5.3）: 逐字复制行被标明为重复, 不计入独立试验."""
    manifest = RunManifest(header=HEADER)
    assert manifest.add_row(row()) == "independent"
    assert manifest.add_row(row()) == "cache_hit_repeat"  # 逐字复制: 标明而非拒绝
    summary = manifest.summary()
    assert summary["independent_trials"] == 1
    assert summary["cache_hit_repeats"] == 1


def test_field_coverage_reports_unmeasured_dimensions() -> None:
    """边界条件: 字段覆盖率把显式 None 记为未测, 供「哪些维度没测」定位."""
    manifest = RunManifest(header=HEADER)
    manifest.add_row(row(), )
    coverage = manifest.field_coverage()
    assert coverage["pair"] == 1.0
    assert coverage["run"] == 1.0
    partial = row(maintenance_tokens=None, guard_status=None)
    manifest2 = RunManifest(header=HEADER)
    manifest2.add_row(partial)
    coverage2 = manifest2.field_coverage()
    assert coverage2["cost"] == round(6 / 7, 4)
    assert coverage2["process"] == round(7 / 8, 4)


def test_manifest_json_roundtrip(tmp_path: Path) -> None:
    """正常路径: 保存后载入, 行与汇总一致且重新通过校验."""
    manifest = RunManifest(header=HEADER)
    manifest.add_row(row())
    manifest.add_row(row(arm="candidate", prompt="p2"))
    path = tmp_path / "manifest.json"
    manifest.save(path)
    reloaded = RunManifest.load(path)
    assert reloaded.summary() == manifest.summary()
    payload = json.loads(path.read_text(encoding="utf8"))
    assert payload["schema_version"] == 1
    assert set(payload["summary"]) == {
        "run_id",
        "n_rows",
        "independent_trials",
        "cache_hit_repeats",
        "by_arm",
        "by_status",
        "by_guard_status",
    }


def test_guard_status_unknown_value_rejected() -> None:
    """异常路径（方案 §2.6）: guard_status 不在约定取值内时拒绝, 防止空值来历被随手写成 ok."""
    manifest = RunManifest(header=HEADER)
    with pytest.raises(ManifestError, match="guard_status"):
        manifest.add_row(row(guard_status="ok"))


def test_summary_shows_old_test_guard_distribution() -> None:
    """边界条件（方案 §2.6）: 旧测试为空的来历在汇总里分开计数, 没有的状态也落 0."""
    manifest = RunManifest(header=HEADER)
    manifest.add_row(row(arm="base", prompt="p1", guard_status="not_run", old_exit=None))
    manifest.add_row(
        row(arm="base", prompt="p2", guard_status="no_protection_tests", old_exit=None)
    )
    manifest.add_row(
        row(arm="base", prompt="p3", guard_status="environment_error", old_exit=2)
    )
    manifest.add_row(row(arm="ev", prompt="p4", guard_status=None, old_exit=None))
    guard = manifest.summary()["by_guard_status"]
    assert guard["not_run"] == 1
    assert guard["no_protection_tests"] == 1
    assert guard["environment_error"] == 1
    assert guard["protected"] == 0
    assert guard["None"] == 1  # 未测如实计入 None


def test_field_groups_match_plan_checklist() -> None:
    """边界条件: 字段组与方案 §5.3 的清单一致, 防止悄悄缩水."""
    assert set(FIELD_GROUPS) == {"run", "pair", "evidence", "process", "cost"}
    assert set(FIELD_GROUPS["run"]) == {
        "run_id", "protocol_version", "code_digest", "dirty_tree_digest",
        "dataset_digest", "split_version",
    }
    assert set(FIELD_GROUPS["cost"]) == {
        "input_tokens", "output_tokens", "maintenance_tokens",
        "add_ms", "search_ms", "total_ms", "cache_hit",
    }
