"""所有组共享输出上限，错误修正只使用已展示源码。"""

import json

from benchmarks.coding import public_solver
from dmsa.memory import SourceRead


def test_one_retry_budget_and_atomic_edits(tmp_path, monkeypatch):
    folder = tmp_path / "src"
    folder.mkdir()
    file = folder / "a.py"
    file.write_text("VALUE = 1\n", encoding="utf8")
    calls = []

    def generate(prompt, model, cache, limit):
        calls.append((prompt, limit))
        assert file.read_text("utf8") == "VALUE = 1\n"
        body = "VALUE = (" if len(calls) == 1 else "VALUE = 2"
        return str(len(calls)), {
            "response": json.dumps(
                {"edits": [{"file": "src/a.py", "first": 1, "last": 1, "replacement": body}]}
            ),
            "eval_count": 120,
            "prompt_eval_count": 50,
        }

    monkeypatch.setattr(public_solver, "_generate", generate)
    result = public_solver.solve(
        tmp_path,
        "value",
        "p",
        "",
        "digest",
        tmp_path,
        repair=True,
        extra=SourceRead("src/a.py", 1, ("VALUE = 1",), "query", ""),
        read_window=str,
    )
    assert [limit for _, limit in calls] == [256, 392]
    assert result["initial_status"] == "invalid_edit"
    assert result["edit_status"] == "edited"
    assert result["output_tokens"] == 240
    assert "Python syntax" in calls[1][0]
    assert file.read_text("utf8") == "VALUE = 2\n"


def test_retry_outside_surface_never_applies(tmp_path, monkeypatch):
    calls = []

    def generate(prompt, model, cache, limit):
        calls.append(limit)
        response = (
            "{"
            if len(calls) == 1
            else '{"edits":[{"file":"missing","first":1,"last":2,"replacement":"x"}]}'
        )
        return "key", {"response": response, "eval_count": 256, "prompt_eval_count": 10}

    monkeypatch.setattr(public_solver, "_generate", generate)
    result = public_solver.solve(tmp_path, "change", "p", "", "digest", tmp_path, repair=True)
    assert calls == [256, 256]
    assert result["edit_status"] == "invalid_edit"
    assert not (tmp_path / "missing").exists()


def test_compile_rejects_break_outside_loop_before_writing(tmp_path):
    target = tmp_path / "module.py"
    target.write_text("value = 1\n", encoding="utf8")
    reply = json.dumps(
        {"edits": [{"file": "module.py", "first": 1, "last": 1, "replacement": "break"}]}
    )
    status, reason = public_solver._apply(tmp_path, {"module.py": "1|value = 1"}, reply)
    assert status == "invalid_edit"
    assert "outside loop" in reason
    assert target.read_text("utf8") == "value = 1\n"
