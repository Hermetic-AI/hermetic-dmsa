"""旧测试保护在父版通过后才报告候选引入的回归。"""

import pytest

from benchmarks.coding.old_test_guard import OldTestGuard
from dmsa.errors import DMSAError


def test_guard_baselines_before_candidate_and_reports_regression(tmp_path, monkeypatch):
    calls = []

    def run(repo, revision, root, nodes, **kwargs):
        calls.append(root.name)
        return (0, "") if root.name == "parent" else (1, "failure")

    monkeypatch.setattr("benchmarks.coding.old_test_guard.independent_tests", run)
    monkeypatch.setattr("benchmarks.coding.old_test_guard.git", lambda *args: b"")
    parent = tmp_path / "parent"
    parent.mkdir()
    guard = OldTestGuard(tmp_path, "rev", parent, ["tests/test_a.py::test_x"])
    assert "tests/test_a.py::test_x" in guard(tmp_path / "candidate")
    assert calls == ["parent", "candidate", "candidate"]


def test_guard_rejects_existing_failure_and_unstable_candidate(tmp_path, monkeypatch):
    outcomes = iter([(1, "old")])
    monkeypatch.setattr(
        "benchmarks.coding.old_test_guard.independent_tests",
        lambda *args, **kwargs: next(outcomes),
    )
    with pytest.raises(DMSAError):
        OldTestGuard(tmp_path, "rev", tmp_path, ["tests/test_a.py::test_x"])
    outcomes = iter([(0, ""), (1, "failure"), (0, "")])
    guard = OldTestGuard(tmp_path, "rev", tmp_path, ["tests/test_a.py::test_x"])
    with pytest.raises(DMSAError):
        guard(tmp_path)


def test_guard_reports_repeatable_exception_for_parameterized_failures(tmp_path, monkeypatch):
    trace = "E   NameError: name 'unique_filename' is not defined\r\n" * 2
    results = iter([(0, ""), (1, trace), (1, trace)])
    monkeypatch.setattr(
        "benchmarks.coding.old_test_guard.independent_tests",
        lambda *args, **kwargs: next(results),
    )
    monkeypatch.setattr("benchmarks.coding.old_test_guard.git", lambda *args: b"")
    guard = OldTestGuard(tmp_path, "rev", tmp_path, ["tests/test_a.py::test_x"])
    assert "NameError: name 'unique_filename' is not defined" in guard(tmp_path)


def test_guard_omits_ambiguous_or_inconsistent_exceptions(tmp_path, monkeypatch):
    results = iter([(0, ""), (1, "E   NameError: first\n"), (1, "E   TypeError: second\n")])
    monkeypatch.setattr(
        "benchmarks.coding.old_test_guard.independent_tests",
        lambda *args, **kwargs: next(results),
    )
    monkeypatch.setattr("benchmarks.coding.old_test_guard.git", lambda *args: b"")
    guard = OldTestGuard(tmp_path, "rev", tmp_path, ["tests/test_a.py::test_x"])
    assert guard(tmp_path) == "Old test regressed: tests/test_a.py::test_x"
