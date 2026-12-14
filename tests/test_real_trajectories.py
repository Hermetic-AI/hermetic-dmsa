"""真实测试轨迹构建器的测试（goal 提示词 P0-C）.

外部依赖（git 检出 / pytest 运行 / 截止点审计）全部用 monkeypatch 替换,
只验证编排逻辑、三分类口径与经验卡发布; 真实运行由 CLI 带 --minutes 硬预算
另行执行。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from benchmarks.coding import real_trajectories as rt
from dmsa.memory import CodingMemory


def case() -> dict[str, object]:
    """一道冻结题的 case 字段（与 independent-plan 的结构一致）."""
    return {
        "repo": "markupsafe",
        "task": "0b6bee071fbd8d4f0f0f",
        "revision": "73e6a4886564a5fff",
        "kind": "bug",
        "nodes": ["tests/test_native.py::test_collapse"],
        "split": "holdout",
        "query": "collapse_space eats valid characters",
    }


FAKE_PATCH = (
    "--- a/src/native.py\n+++ b/src/native.py\n@@ -10,3 +10,3 @@\n"
    ' def collapse():\n-    return ""\n+    return value\n'
)


def test_classify_exit_three_way() -> None:
    """三分类口径与 old_tests 一致: 0 通过 / 1 失败 / 其余环境异常."""
    assert rt.classify_exit(0) == "passed"
    assert rt.classify_exit(1) == "failed"
    assert rt.classify_exit(2) == "environment_error"
    assert rt.classify_exit(None) == "environment_error"


def test_gold_source_patch_excludes_test_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """参考补丁只取源码文件: 测试文件改动由判分侧消费, 不进补丁."""
    calls: list[tuple[object, ...]] = []

    def fake_git(repo: object, *args: str) -> bytes:
        calls.append(args)
        if "--name-only" in args:
            return b"src/_native.py\ntests/test_escape.py\n"
        return b"PATCH TEXT"

    monkeypatch.setattr(rt, "git", fake_git)
    patch = rt.gold_source_patch(tmp_path, "rev", "task")
    assert patch == "PATCH TEXT"
    diff_call = next(call for call in calls if "--name-only" not in call)
    assert "src/_native.py" in diff_call
    assert not any("tests/" in part for part in diff_call if isinstance(part, str))


def test_plan_items_marks_missing_checkouts(tmp_path: Path) -> None:
    """边界条件: 检出不在盘上的题标记 available=False, 由调用方跳过而不是报错."""
    lab = tmp_path / "lab"
    (lab / "sources" / "markupsafe" / ".git").mkdir(parents=True)
    plan = tmp_path / "plan.json"
    plan.write_text(
        json.dumps(
            {
                "items": [
                    {"case": {"repo": "markupsafe", "task": "t1", "revision": "r1"}},
                    {"case": {"repo": "tenacity", "task": "t2", "revision": "r2"}},
                ]
            }
        ),
        encoding="utf8",
    )
    items = rt.plan_items(plan, lab)
    assert [entry["available"] for entry in items] == [True, False]


def test_run_task_records_pair_and_publishes_card(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """正常路径: 修复前失败 + 修复后通过 → pre_fail_post_pass=1, 发布带字段证据的经验卡."""
    monkeypatch.setattr(rt, "audit_check", lambda *a, **k: "visible")
    monkeypatch.setattr(rt, "gold_source_patch", lambda *a: FAKE_PATCH)
    monkeypatch.setattr(rt, "apply_patch", lambda root, patch: True)
    monkeypatch.setattr(
        rt,
        "checkout",
        lambda repo, revision, root: root.mkdir(parents=True, exist_ok=True),
    )
    exits = {"original": 1, "patched": 0}

    def fake_tests(repo: object, revision: str, root: Path, nodes: list[str]) -> tuple[int, str]:
        which = "patched" if root.name == "fixed" else "original"
        return exits[which], ""

    monkeypatch.setattr(rt, "independent_tests", fake_tests)
    memory = CodingMemory(tmp_path / "traj.sqlite")
    try:
        report = rt.run_task(case(), tmp_path, memory, deadline=float("inf"))
        assert report["cutoff_visibility"] == "visible"
        assert report["pre_fail_post_pass"] == 1
        assert report["published_cards"] == 1
        assert report["published_evidence_fields"] > 0
        assert report["checks"][0]["y_original"] == "failed"
        assert report["checks"][0]["y_patched"] == "passed"
    finally:
        memory.close()


def test_run_task_without_patch_or_failed_apply_reports_honestly(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """边界条件: 无源码改动或补丁应用失败时 y_patched=None, 不发布卡, 不猜."""
    monkeypatch.setattr(rt, "audit_check", lambda *a, **k: "visible")
    monkeypatch.setattr(rt, "gold_source_patch", lambda *a: "")
    monkeypatch.setattr(
        rt,
        "checkout",
        lambda repo, revision, root: root.mkdir(parents=True, exist_ok=True),
    )
    monkeypatch.setattr(rt, "independent_tests", lambda *a: (1, ""))
    memory = CodingMemory(tmp_path / "traj.sqlite")
    try:
        report = rt.run_task(case(), tmp_path, memory, deadline=float("inf"))
        assert report["patch_chars"] == 0
        assert report["checks"][0]["y_patched"] is None
        assert report["published_cards"] == 0
    finally:
        memory.close()


def test_run_task_future_commit_never_publishes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """发布纪律（真实运行暴露）: 参考修复在截止点之后, 即使测量成立也不发布经验卡."""
    monkeypatch.setattr(rt, "audit_check", lambda *a, **k: "future_commit")
    monkeypatch.setattr(rt, "gold_source_patch", lambda *a: FAKE_PATCH)
    monkeypatch.setattr(rt, "apply_patch", lambda root, patch: True)
    monkeypatch.setattr(
        rt,
        "checkout",
        lambda repo, revision, root: root.mkdir(parents=True, exist_ok=True),
    )
    monkeypatch.setattr(rt, "independent_tests", lambda *a: (1, ""))
    memory = CodingMemory(tmp_path / "traj.sqlite")
    try:
        report = rt.run_task(case(), tmp_path, memory, deadline=float("inf"))
        assert report["cutoff_visibility"] == "future_commit"
        assert report["published_cards"] == 0
        assert report["published_evidence_fields"] == 0
    finally:
        memory.close()


def test_run_plan_respects_time_budget(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """硬时间预算: 已过期时不再尝试任何任务, 计数如实为 0."""
    plan = tmp_path / "plan.json"
    plan.write_text(
        json.dumps({"items": [{"case": {"repo": "markupsafe", "task": "t1", "revision": "r1"}}]}),
        encoding="utf8",
    )
    lab = tmp_path / "lab"
    (lab / "sources" / "markupsafe" / ".git").mkdir(parents=True)

    def explode(*a: object, **k: object) -> None:
        raise AssertionError("deadline 已过, 不应再跑任务")

    monkeypatch.setattr(rt, "run_task", explode)
    payload = rt.run_plan(plan, lab, max_tasks=3, minutes=0.0, db_path=None)
    assert payload["counts"]["n_tasks_attempted"] == 0
    assert payload["official_score"] is None
