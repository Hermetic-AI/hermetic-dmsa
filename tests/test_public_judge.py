"""回放中候选编辑导致的导入错误须计为解题失败，环境异常需要另报。"""

import pytest

from benchmarks.coding import public_cases, public_judge


def test_async_judge_distinguishes_real_assertion_from_missing_plugin(tmp_path, monkeypatch):
    (tmp_path / "pyproject.toml").write_text(
        '[tool.pytest.ini_options]\nasyncio_mode = "auto"\n', encoding="utf8"
    )
    nodes = ["tests/test_task.py::test_task"]
    body = "async def test_task():\n    assert True\n"
    monkeypatch.setattr(public_cases, "git", lambda *_args: body.encode())
    status, detail = public_cases.independent_tests(tmp_path, "ref", tmp_path, nodes)
    assert status == 0, detail
    body = body.replace("True", "False")
    assert public_cases.independent_tests(tmp_path, "ref", tmp_path, nodes)[0] == 1
    actual = public_cases.importlib.util.find_spec
    monkeypatch.setattr(
        public_cases.importlib.util,
        "find_spec",
        lambda name: None if name == "pytest_asyncio" else actual(name),
    )
    assert public_cases.independent_tests(tmp_path, "ref", tmp_path, nodes)[0] == 2


@pytest.mark.parametrize(
    ("changed", "retry_message", "expected"),
    [(True, "undefined", 1), (False, "undefined", 2), (True, "other", 2)],
)
@pytest.mark.parametrize("absolute_frame", [False, True])
def test_candidate_import_failure_requires_changed_frame_and_repro(
    tmp_path, monkeypatch, changed, retry_message, expected, absolute_frame
):
    original = "x = 1"
    (tmp_path / "model.py").write_text("x = missing" if changed else original, encoding="utf8")
    case = {"task": "fixed", "revision": "base", "nodes": ["tests/test_model.py::test_model"]}

    def materialize(repo, revision, root):
        (root / "model.py").write_text(original, encoding="utf8")

    attempts = []

    def run(repo, ref, root, nodes):
        if root != tmp_path:
            return 1, "test_model FAILED"
        attempts.append(root)
        error = "undefined" if len(attempts) == 1 else retry_message
        frame = (
            f'  File "{tmp_path / "model.py"}", line 1'
            if absolute_frame
            else "model.py:1: in <module>"
        )
        return 2, f"{frame}\nE   NameError: {error}"

    monkeypatch.setattr(public_judge, "checkout", materialize)
    monkeypatch.setattr(public_judge, "independent_tests", run)
    code, detail = public_judge.judge(tmp_path, case, tmp_path, "edited")
    assert code == expected
    assert ("candidate_edit_broke_collection" in detail) == (expected == 1)


def test_long_no_collector_tail_is_replayed_with_the_actual_stack(tmp_path, monkeypatch):
    (tmp_path / "model.py").write_text("x = bad()", encoding="utf8")
    case = {"task": "fix", "revision": "parent", "nodes": ["tests/test_model.py::test_new"]}

    def checkout(repo, ref, dest):
        (dest / "model.py").write_text("x = 1", encoding="utf8")

    calls = []

    def run(repo, ref, dest, nodes, *, trace=False):
        calls.append((dest == tmp_path, trace))
        if dest != tmp_path:
            return 1, "one test failed"
        if not trace:
            return 2, "ERROR: found no collectors\n" * 150
        return 2, "model.py:1: in <module>\nE   TypeError: bad() requires an argument"

    monkeypatch.setattr(public_judge, "checkout", checkout)
    monkeypatch.setattr(public_judge, "independent_tests", run)
    code, detail = public_judge.judge(tmp_path, case, tmp_path, "edited")
    assert code == 1
    assert "candidate_edit_broke_collection" in detail
    assert calls == [(True, False), (True, True), (False, False), (True, True)]
