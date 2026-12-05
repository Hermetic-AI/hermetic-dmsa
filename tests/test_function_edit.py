"""函数内行号、语法、缩进和失败重试须与调用方展示的窗口一致。"""

import ast
import json

import pytest

from benchmarks.coding import public_solver
from benchmarks.coding.function_edit import editable_function
from dmsa.memory import CodingMemoryValidationError, SourceRead


def test_scope_excludes_headers_shared_lines_nested_functions_and_unshown_rows():
    lines = (
        "def convert(x):",
        "    def helper():",
        "        return 42",
        "    if x:",
        "        y = 1; z = 2",
        "        return (",
        "            x + 1)",
        "    return x",
        "def sibling():",
        "    return 1",
    )
    src = {"src/a.py": "\n".join(lines)}
    read = SourceRead("src/a.py", 2, lines[1:7], "executed_line", "convert")
    contract = editable_function(read, src)
    assert contract.spans == {6: (7, "        ")}
    patch = json.loads(
        contract.expand(json.dumps({"line": 6, "replacement": "if x > 3:\n    return 0\nreturn x"}))
    )
    assert patch["edits"] == [
        {
            "file": "src/a.py",
            "first": 6,
            "last": 7,
            "replacement": "        if x > 3:\n            return 0\n        return x",
        }
    ]
    assert editable_function(read, {}) is None
    assert editable_function(read, {"src/a.py": "def convert(): pass"}) is None


def test_preserves_string_value_and_rejects_out_of_scope_or_unterminated_edits():
    lines = ("def label():", "    return 'old'")
    read = SourceRead("p.py", 1, lines, "executed_line", "label")
    edit = editable_function(read, {"p.py": "\n".join(lines)})
    replacement = 'return """start\n  two spaces\nend"""'
    code = json.loads(edit.expand(json.dumps({"line": 2, "replacement": replacement})))["edits"][0][
        "replacement"
    ]
    assert ast.parse("def f():\n" + code).body[0].body[0].value.value == "start\n  two spaces\nend"
    assert json.loads(edit.expand('{"line":0,"replacement":""}')) == {"edits": []}
    for invalid in (
        {"line": 2, "replacement": 'return ("old")  # spelling only'},
        {"line": 1, "replacement": ""},
        {"line": True, "replacement": "return 1"},
        {"line": 2, "replacement": 'return """'},
        {"line": 2, "replacement": "return 1", "file": "other.py"},
    ):
        with pytest.raises(CodingMemoryValidationError):
            edit.expand(json.dumps(invalid))


def test_scoped_solver_restores_indent_and_retries_on_invalid_statement(tmp_path, monkeypatch):
    folder = tmp_path / "src"
    folder.mkdir()
    lines = ("def label(x):", "    return x", "def other():", "    return 5")
    path = folder / "p.py"
    path.write_text("\n".join(lines) + "\n", encoding="utf8")
    read = SourceRead("src/p.py", 1, lines[:2], "executed_line", "label")
    calls = []

    def generate(prompt, model, cache, limit, *, schema):
        calls.append(limit)
        assert schema["properties"]["line"]["enum"] == [0, 2]
        assert "Edit only src/p.py::label" in prompt
        answer = {"line": 3 if len(calls) == 1 else 2, "replacement": "return str(x)"}
        return str(len(calls)), {
            "response": json.dumps(answer),
            "eval_count": 27,
            "prompt_eval_count": 90,
        }

    monkeypatch.setattr(public_solver, "_generate", generate)
    result = public_solver.solve(
        tmp_path,
        "label",
        "p",
        "",
        "local",
        tmp_path,
        extra=read,
        read_window=str,
        repair=True,
        first_limit=256,
        scoped=True,
    )
    assert calls == [256, 256]
    assert result["initial_status"] == "invalid_edit"
    assert result["edit_status"] == "edited"
    assert path.read_text("utf8").splitlines() == [lines[0], "    return str(x)", *lines[2:]]
