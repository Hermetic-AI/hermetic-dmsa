"""真实复测对构造器与预试验选题的测试（goal 提示词 P0-C 记忆侧 / P1-A 选型）.

验收: 祖先提交里测试体变化的检查节点; 复测对只在「修改前失败、修改后通过」时拼进
回合; 无相反对时保持无回执形态; 选题规则确定性、按仓配额、缺检出不替补、落盘后
内容不同即拒绝覆盖。
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from benchmarks.coding import history_receipts as hr
from benchmarks.coding import pilot_plan as pp
from benchmarks.coding.cutoff_visibility import FUTURE_COMMIT, VISIBLE
from benchmarks.coding.pilot_arms import PilotError
from dmsa.errors import DMSAError

TEST = "tests/test_demo.py"


def git(repo: Path, *args: str) -> str:
    """在临时仓库里跑一条 git 命令。"""
    run = subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
        check=True,
        capture_output=True,
        text=True,
    )
    return run.stdout.strip()


def repo_with_tests(root: Path) -> Path:
    """三次提交: 加测试 → 改测试体并新增一个测试 → 只改源码。"""
    repo = root / "sources" / "demo"
    (repo / "tests").mkdir(parents=True)
    git(repo, "init")
    (repo / TEST).write_text("def test_a():\n    assert True\n", encoding="utf8")
    git(repo, "add", ".")
    git(repo, "commit", "-m", "add test")
    (repo / TEST).write_text(
        "def test_a():\n    assert False\n\n\ndef test_b():\n    assert 1\n", encoding="utf8"
    )
    git(repo, "commit", "-am", "change tests")
    (repo / "demo.py").write_text("x = 1\n", encoding="utf8")
    git(repo, "add", ".")
    git(repo, "commit", "-m", "source only")
    return repo


def test_turn_nodes_lists_changed_tests_only(tmp_path: Path) -> None:
    """正常 / 边界: 测试体变化与新增测试算检查节点; 只改源码的提交为空。"""
    repo = repo_with_tests(tmp_path)
    changed, source_only = git(repo, "rev-parse", "HEAD~1"), git(repo, "rev-parse", "HEAD")
    assert hr.turn_nodes(repo, changed) == [f"{TEST}::test_a", f"{TEST}::test_b"]
    assert hr.turn_nodes(repo, source_only) == []
    with pytest.raises(subprocess.CalledProcessError):
        hr.turn_nodes(repo, "0" * 40)


def test_turn_status_and_upgrade_turn_keep_causal_order(tmp_path: Path) -> None:
    """正常路径: 只有相反对才进回合, 失败行在补丁前、通过行在补丁后。"""
    opposite = [{"node": "t.py::test_x", "before": "failed", "after": "passed"}]
    still_failing = [{"node": "t.py::test_x", "before": "failed", "after": "failed"}]
    base = {
        "request_id": "r",
        "session_id": "r",
        "messages": [{"role": "user", "content": "u"}, {"role": "assistant", "content": "diff"}],
    }
    upgraded = hr.upgrade_turn(base, opposite)
    assert [m["role"] for m in upgraded["messages"]] == ["user", "tool", "assistant", "tool"]
    assert upgraded["messages"][1]["content"] == "t.py::test_x FAILED\n"
    assert upgraded["messages"][3]["content"] == "t.py::test_x PASSED\n"
    assert upgraded["receipt_status"] == hr.FAIL_THEN_PASS
    unchanged = hr.upgrade_turn(base, still_failing)
    assert unchanged["messages"] == base["messages"]
    assert unchanged["receipt_status"] == hr.NO_OPPOSITE_PAIR
    assert hr.turn_status([]) == hr.NO_OPPOSITE_PAIR


def test_receipt_text_never_synthesises_a_verdict() -> None:
    """边界条件: 环境异常的行不写进回执 —— 不合成判定。"""
    pairs = [
        {"node": "a.py::test_x", "before": "environment_error", "after": "passed"},
        {"node": "b.py::test_y", "before": "failed", "after": "passed"},
    ]
    assert hr.receipt_text(pairs, "before") == "b.py::test_y FAILED\n"
    assert hr.receipt_text(pairs, "after") == "a.py::test_x PASSED\nb.py::test_y PASSED\n"
    assert hr.receipt_text([], "after") == ""


def test_measure_runs_both_versions_and_classifies(monkeypatch: pytest.MonkeyPatch) -> None:
    """正常路径: 两个隔离检出各跑一次, 退出码按三分类记成 before / after。"""
    monkeypatch.setattr(hr, "checkout", lambda repo, rev, root: None)
    monkeypatch.setattr(
        hr,
        "independent_tests",
        lambda repo, rev, root, nodes: (1 if root.name == "before" else 0, ""),
    )
    pairs = hr.measure(Path("."), "ref", ["a.py::test_x"])
    assert pairs == [{"node": "a.py::test_x", "before": "failed", "after": "passed"}]


def test_build_reports_visibility_and_time_budget(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """正常 / 边界: 已过期的预算不量任何回合; 有预算时量回合并按题记可见性与相反对。"""
    lab = tmp_path / "lab"
    (lab / "sources" / "demo" / ".git").mkdir(parents=True)
    plan = tmp_path / "plan.json"
    plan.write_text(
        json.dumps(
            {
                "items": [
                    {
                        "case": {"repo": "demo", "task": "t", "revision": "c"},
                        "history": [
                            {
                                "request_id": "r1",
                                "session_id": "r1",
                                "messages": [
                                    {"role": "user", "content": "u"},
                                    {"role": "assistant", "content": "diff"},
                                ],
                            }
                        ],
                    }
                ]
            }
        ),
        encoding="utf8",
    )
    monkeypatch.setattr(hr, "_visibility", lambda case, ref, repo: VISIBLE)
    expired = hr.build(plan, [lab], minutes=0.0)
    assert expired["stopped_reason"] == "time_budget"
    assert expired["counts"]["n_turns_measured"] == 0
    opposite = [{"node": "t.py::test_x", "before": "failed", "after": "passed"}]
    monkeypatch.setattr(hr, "measure_turn", lambda repo, ref: {"ref": ref, "pairs": opposite})
    done = hr.build(plan, [lab], minutes=5.0)
    assert done["stopped_reason"] is None
    assert done["counts"]["visibility"] == {
        VISIBLE: 1,
        FUTURE_COMMIT: 0,
        "missing": 0,
        "unknown": 0,
    }
    assert done["counts"]["n_receipt_turns"] == 1
    assert done["items"][0]["history"][0]["receipt_status"] == hr.FAIL_THEN_PASS


def pool() -> list[dict]:
    """两个仓的开发题候选: demo 有 4 道（2 bug 2 feature）, other 只有 1 道。"""
    rows = []
    for repo, tasks in (("demo", ["b1", "f1", "b2", "f2"]), ("other", ["x1"])):
        for task in tasks:
            kind = "bug" if task.startswith("b") else "feature"
            rows.append(
                {"case": {"repo": repo, "task": task, "kind": kind}, "history": [], "record": None}
            )
    return rows


def test_select_is_deterministic_and_balances_kinds() -> None:
    """正常路径: 同输入同输出; 仓内两类均衡; 每仓取满配额。"""
    first, short = pp.select(pool(), per_repo={"demo": 4, "other": 1})
    again, _ = pp.select(pool(), per_repo={"demo": 4, "other": 1})
    assert [row["case"]["task"] for row in first] == [row["case"]["task"] for row in again]
    kinds = [row["case"]["kind"] for row in first if row["case"]["repo"] == "demo"]
    assert kinds.count("bug") == 2
    assert len(first) == 5
    assert short == {}


def test_select_reports_shortfall_without_substituting() -> None:
    """边界条件: 某仓开发题不足配额时如实少取并给缺口说明, 不从别的仓替补。"""
    picked, short = pp.select(pool(), per_repo={"demo": 2, "other": 3})
    assert [row["case"]["repo"] for row in picked].count("other") == 1
    assert "other" in short
    assert "只有 1 道" in short["other"][0]


def test_candidates_excludes_holdout_and_lists_unfrozen(tmp_path: Path) -> None:
    """正常 / 异常: 保留题候选列入排除清单; 有登记没题面的开发题单列; 未登记的忽略。"""
    from benchmarks.coding.task_registry import PURPOSE_DEVELOPMENT, TaskRecord, TaskRegistry

    def record(repo: str, task: str, purpose: str) -> TaskRecord:
        return TaskRecord(repo, repo, task, "", task, "q", "d", purpose)

    registry = TaskRegistry(tmp_path / "r.json")
    registry.register(
        [
            record("demo", "d1", PURPOSE_DEVELOPMENT),
            record("demo", "h1", "holdout-candidate"),
            record("demo", "d2", PURPOSE_DEVELOPMENT),
        ]
    )
    plans = [
        {
            "items": [
                {"noise": "relevant", "case": {"repo": "demo", "task": "d1"}, "history": []},
                {"noise": "relevant", "case": {"repo": "demo", "task": "h1"}, "history": []},
                {"noise": "relevant", "case": {"repo": "demo", "task": "ghost"}, "history": []},
                {"noise": "noisy", "case": {"repo": "demo", "task": "d2"}, "history": []},
            ]
        }
    ]
    pool_rows, excluded = pp.candidates(registry, plans, tmp_path / "r.json")
    assert [row["case"]["task"] for row in pool_rows] == ["d1"]
    assert excluded["not_development"] == ["demo/h1 holdout-candidate"]
    assert excluded["no_frozen_case"] == ["demo/d2"]


def test_freeze_refuses_to_overwrite_and_needs_twelve(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """异常路径: 开发题不足 12 道直接停止; 计划已存在且内容不同时拒绝覆盖。"""
    from benchmarks.coding.task_registry import PURPOSE_DEVELOPMENT, TaskRecord, TaskRegistry

    lab = tmp_path / "lab"
    for repo in ("demo", "other"):
        (lab / "sources" / repo / ".git").mkdir(parents=True)
    registry = TaskRegistry(tmp_path / "r.json")
    items = []
    for index in range(12):
        task = f"t{index:02d}"
        repo = "demo" if index % 2 else "other"
        items.append(
            {
                "noise": "relevant",
                "case": {
                    "repo": repo,
                    "task": task,
                    "kind": "bug",
                    "revision": "r",
                    "query": "q",
                    "nodes": [],
                },
                "history": [
                    {
                        "request_id": "h",
                        "session_id": "h",
                        "messages": [
                            {"role": "user", "content": "u"},
                            {"role": "assistant", "content": "diff"},
                        ],
                    }
                ],
            }
        )
        registry.register([TaskRecord(repo, repo, task, "", task, "q", "d", PURPOSE_DEVELOPMENT)])
    (lab / pp.PLAN_NAMES[0]).write_text(json.dumps({"items": items}), encoding="utf8")
    monkeypatch.setattr(pp, "audit_check", lambda *a, **k: VISIBLE)
    monkeypatch.setattr(pp, "PER_REPO", {"demo": 6, "other": 5})
    with pytest.raises(DMSAError, match="开发题不足"):
        pp.freeze(tmp_path / "out.json", [lab], tmp_path / "r.json")
    monkeypatch.setattr(pp, "PER_REPO", {"demo": 6, "other": 6})
    out = tmp_path / "plan.json"
    manifest = pp.freeze(out, [lab], tmp_path / "r.json")
    assert manifest["n_items"] == 12
    assert manifest["repos"] == ["demo", "other"]
    assert manifest["excluded"]["not_development"] == []
    out.write_text("{}", encoding="utf8")
    with pytest.raises(DMSAError, match="refuse to overwrite"):
        pp.freeze(out, [lab], tmp_path / "r.json")
    assert pp.repo_path([lab], "other").name == "other"
    with pytest.raises(PilotError, match="checkout missing"):
        pp.repo_path([lab], "nowhere")
