"""旧测试保护状态的测试（方案 §2.6）: ``old_exit`` 为空的来历分开显示.

覆盖: 历史回执按字段推导、落盘状态优先、预检明细区分「确无旧测试」与
「环境异常」、按臂分布, ``parents`` 的预检明细, 以及消融执行器在各种来历下
落盘正确的 ``guard_status``。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from benchmarks.coding import budget_ablation, frozen_ablation
from benchmarks.coding.old_tests import (
    ENVIRONMENT_ERROR,
    GUARD_STATUSES,
    NO_PROTECTION_TESTS,
    NOT_RUN,
    PROTECTED,
    REGRESSED,
    GuardStatusError,
    guard_after_target_pass,
    guard_distribution,
    guard_status,
)
from dmsa.errors import DMSAError

TEST_FILE = (
    b"def test_target():\n    pass\n\n\n"
    b"def test_old():\n    pass\n\n\n"
    b"def test_red():\n    pass\n"
)


@pytest.mark.parametrize(
    ("row", "expected"),
    [
        ({"judged": False, "test_exit": None, "old_exit": None}, NOT_RUN),
        ({"judged": True, "test_exit": 1, "old_exit": None}, NOT_RUN),
        ({"judged": True, "test_exit": 0, "old_exit": None}, NO_PROTECTION_TESTS),
        ({"judged": True, "test_exit": 0, "old_exit": 0}, PROTECTED),
        ({"judged": True, "test_exit": 0, "old_exit": 1}, REGRESSED),
        ({"judged": True, "test_exit": 0, "old_exit": 2}, ENVIRONMENT_ERROR),
    ],
)
def test_guard_status_derived_from_receipt_fields(row: dict[str, Any], expected: str) -> None:
    """历史回执没有 guard_status 时按落盘字段推导: 未运行 / 确无保护测试 / 三种退出码."""
    assert guard_status(row) == expected


def test_stamped_guard_status_wins_over_derivation() -> None:
    """落盘状态优先: 执行器在知情点记下的环境异常不会被推导改写成「确无保护测试」."""
    row = {"judged": True, "test_exit": 0, "old_exit": None, "guard_status": ENVIRONMENT_ERROR}
    assert guard_status(row) == ENVIRONMENT_ERROR


def test_unknown_stamped_guard_status_rejected() -> None:
    """异常路径: 落盘状态不在约定取值内时拒绝."""
    with pytest.raises(GuardStatusError, match="unknown old-test guard status"):
        guard_status({"guard_status": "ok"})


@pytest.mark.parametrize(
    ("audit", "old_exit", "expected"),
    [
        ({}, None, NO_PROTECTION_TESTS),
        ({"candidates": 0}, None, NO_PROTECTION_TESTS),
        ({"candidates": 2, "precheck_exit": 1}, None, NO_PROTECTION_TESTS),
        ({"candidates": 2, "precheck_exit": 2}, None, ENVIRONMENT_ERROR),
        ({"candidates": 1, "precheck_exit": 0}, 0, PROTECTED),
        ({"candidates": 1, "precheck_exit": 0}, 1, REGRESSED),
        ({"candidates": 1, "precheck_exit": 0}, 2, ENVIRONMENT_ERROR),
    ],
)
def test_guard_after_target_pass_uses_precheck_audit(
    audit: dict[str, int], old_exit: int | None, expected: str
) -> None:
    """目标通过后: 预检环境异常不报成「确无保护测试」; 旧测试退出码决定其余三种."""
    assert guard_after_target_pass(audit, old_exit) == expected
    assert guard_after_target_pass(None, old_exit) == (
        guard_after_target_pass({}, old_exit)
    )


def test_guard_distribution_fills_every_status_per_arm() -> None:
    """按臂分布: 每种状态都落键（没有也为 0）, 占比分母是该臂行数."""
    rows = [
        {"arm": "base", "judged": True, "test_exit": 0, "old_exit": 0},
        {"arm": "base", "judged": True, "test_exit": 0, "old_exit": None},
        {"arm": "base", "judged": False, "test_exit": None, "old_exit": None},
        {"arm": "out512", "judged": False, "test_exit": None, "old_exit": None},
    ]
    by_arm = guard_distribution(rows)
    base = by_arm["base"]
    assert base["rows"] == 3
    assert set(base["guard"]) == set(GUARD_STATUSES)
    assert base["guard"][PROTECTED] == 1
    assert base["guard"][NO_PROTECTION_TESTS] == 1
    assert base["guard"][NOT_RUN] == 1
    assert base["guard"][REGRESSED] == 0
    assert base["guard_rate"][PROTECTED] == round(1 / 3, 4)
    assert by_arm["out512"]["guard"][NOT_RUN] == 1


def test_parents_audit_reports_candidates_and_precheck_exit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """预检明细: 旧测试存在但预检环境异常时, audit 记下候选数与退出码而不是只剩空列表."""
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_x.py").write_bytes(TEST_FILE)
    calls: list[list[str]] = []

    def broken(repo: Any, revision: str, root: Path, nodes: list[str]) -> tuple[int, str]:
        calls.append(list(nodes))
        return 2, "collection error"

    monkeypatch.setattr(frozen_ablation, "independent_tests", broken)
    case = {"nodes": ["tests/test_x.py::test_target"], "revision": "abc"}
    audit: dict[str, int] = {}
    assert frozen_ablation.parents(tmp_path, case, tmp_path, audit) == []
    assert audit == {"candidates": 2, "precheck_exit": 2}
    assert len(calls) == 3  # 一组预检 + 逐个复核
    assert guard_after_target_pass(audit, None) == ENVIRONMENT_ERROR


def test_parents_audit_without_candidates_skips_precheck(tmp_path: Path) -> None:
    """父版本里没有旧测试: 只记候选数 0, 不跑预检, 这才是「确无保护测试」."""
    audit: dict[str, int] = {}
    case = {"nodes": [], "revision": "abc"}
    assert frozen_ablation.parents(tmp_path, case, tmp_path, audit) == []
    assert audit == {"candidates": 0}
    assert guard_after_target_pass(audit, None) == NO_PROTECTION_TESTS


def test_parents_returns_clean_guards_and_records_precheck(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """预检通过: 返回干净的旧测试节点, 明细记退出码 0."""
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_x.py").write_bytes(TEST_FILE)
    monkeypatch.setattr(
        frozen_ablation, "independent_tests", lambda *args: (0, ""), raising=True
    )
    case = {"nodes": ["tests/test_x.py::test_target"], "revision": "abc"}
    audit: dict[str, int] = {}
    nodes = frozen_ablation.parents(tmp_path, case, tmp_path, audit)
    assert nodes == ["tests/test_x.py::test_old", "tests/test_x.py::test_red"]
    assert audit == {"candidates": 2, "precheck_exit": 0}


def _wire(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    *,
    edit_status: str = "edited",
    target_exit: int | None = 0,
    old_nodes: tuple[str, ...] = (),
    audit: dict[str, int] | None = None,
    old_exit: int = 0,
    solve_error: DMSAError | None = None,
) -> dict[str, Any]:
    """把消融执行器的外部依赖换成桩, 返回一次执行的回执."""
    item = {"project": "p", "task": "t" * 40, "noise": "relevant", "split": "dev"}
    item["previous_points"] = []
    case = {"revision": "abc", "query": "fix the failing cache test"}
    solved: dict[str, Any] = {
        "edit_status": edit_status,
        "first_complete": True,
        "final_complete": True,
        "initial_status": "ok",
        "initial_error": "",
        "final_error": "",
        "input_tokens": 10,
        "output_tokens": 5,
        "prompt_hashes": [],
    }
    run_guards: list[list[str]] = []

    def fake_solve(*args: Any, **kwargs: Any) -> dict[str, Any]:
        if solve_error is not None:
            raise solve_error
        return solved

    def fake_parents(repo: Any, c: dict[str, Any], root: Path, audit_dict=None) -> list[str]:
        if audit is not None and audit_dict is not None:
            audit_dict.update(audit)
        return list(old_nodes)

    def fake_old_tests(repo: Any, revision: str, root: Path, nodes: list[str]) -> tuple[int, str]:
        run_guards.append(list(nodes))
        return old_exit, ""

    monkeypatch.setattr(budget_ablation, "item_inputs", lambda item, labs: (tmp_path, case, None))
    monkeypatch.setattr(budget_ablation, "raw_evidence", lambda *a, **k: {"raw": "evidence"})
    monkeypatch.setattr(budget_ablation, "window_at", lambda *a: "evidence window")
    monkeypatch.setattr(budget_ablation, "frozen_reads", lambda root, points: [None, None])
    monkeypatch.setattr(budget_ablation, "checkout", lambda *a: None)
    monkeypatch.setattr(budget_ablation, "solve", fake_solve)
    monkeypatch.setattr(budget_ablation, "judge", lambda *a: (target_exit, ""))
    monkeypatch.setattr(budget_ablation, "parents", fake_parents)
    monkeypatch.setattr(budget_ablation, "independent_tests", fake_old_tests)
    row = budget_ablation.execute(item, [], None, "model", tmp_path, "base", 0, "")
    return {"row": row, "run_guards": run_guards}


@pytest.mark.parametrize(
    ("kwargs", "expected", "runs_old_tests"),
    [
        ({"edit_status": "no_edit"}, NOT_RUN, False),
        ({"target_exit": 1}, NOT_RUN, False),
        ({"target_exit": None}, NOT_RUN, False),
        ({}, NO_PROTECTION_TESTS, False),
        ({"audit": {"candidates": 2, "precheck_exit": 2}}, ENVIRONMENT_ERROR, False),
        ({"old_nodes": ("tests/test_x.py::test_old",)}, PROTECTED, True),
        ({"old_nodes": ("tests/test_x.py::test_old",), "old_exit": 1}, REGRESSED, True),
        ({"old_nodes": ("tests/test_x.py::test_old",), "old_exit": 2}, ENVIRONMENT_ERROR, True),
    ],
)
def test_execute_stamps_guard_status(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    kwargs: dict[str, Any],
    expected: str,
    runs_old_tests: bool,
) -> None:
    """执行器在知情点落盘: 未运行 / 确无保护测试 / 环境异常 / 全过 / 回归."""
    wired = _wire(monkeypatch, tmp_path, **kwargs)
    assert wired["row"]["guard_status"] == expected
    assert bool(wired["run_guards"]) == runs_old_tests
    # 落盘状态与回执其余字段自洽
    assert guard_status(wired["row"]) == expected


def test_execute_records_not_run_when_generation_incomplete(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """生成未完成时旧测试没跑, 回执如实记未运行而不是留空."""
    wired = _wire(monkeypatch, tmp_path, solve_error=DMSAError("truncated"))
    row = wired["row"]
    assert row["status"] == "incomplete_generation"
    assert row["guard_status"] == NOT_RUN
    assert row["old_exit"] is None
    assert not row["pass"]
