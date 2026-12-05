"""补读定位、同名消歧、边界、与解题器实际编辑权限的回归用例。"""

import json

import pytest

from benchmarks.coding import generation_cache, public_solver
from dmsa.memory import CodingMemoryValidationError, SourceRead, SourceReader


def test_history_disambiguates_same_named_methods_and_respects_hidden_gap():
    files = dict.fromkeys(
        ("a.py", "b.py"), "class Table:\n    def refresh(self):\n        return self.value"
    )
    reader = SourceReader(files)
    kwargs = {"token_count": len, "max_tokens": 90}
    shown = {"b.py": {1, 2}}
    query_only = reader.read("refresh value", "", shown, **kwargs)
    actual = reader.read("refresh value", "[path=b.py][symbol=Table.refresh]", shown, **kwargs)
    assert actual == SourceRead(
        "b.py", 3, ("        return self.value",), "history_symbol", "Table.refresh"
    )
    assert query_only.path == "a.py"
    assert len(actual.text) <= 90


def test_unknown_paths_or_ambiguous_symbols_reuse_query_and_tiny_budgets_abstain():
    files = dict.fromkeys(("a.py", "b.py"), "def price():\n    return balance")
    reader = SourceReader(files)
    expected = reader.read("balance", "", {}, token_count=len)
    for hint in ("[path=../else.py][symbol=price]", "[symbol=price]", "[path=retired.py]"):
        assert reader.read("balance", hint, {}, token_count=len) == expected
    assert reader.read("balance", "", {}, token_count=len, max_tokens=1) is None
    assert reader.read("unknown", "", {}, token_count=len) is None
    with pytest.raises(CodingMemoryValidationError):
        reader.read("price", "", {}, token_count=len, max_tokens=0)
    with pytest.raises(CodingMemoryValidationError):
        SourceReader({"../other.py": "return 1"})


def test_solver_edits_extra_line_only_if_exposed_in_current_checkout(tmp_path, monkeypatch):
    src = tmp_path / "src"
    src.mkdir()
    target = src / "config.py"
    target.write_text("VALUE = 1\n", encoding="utf8")
    extra = SourceRead("src/config.py", 1, ("VALUE = 1",), "query", "")
    prompts = []

    def response(req, timeout):
        import io

        prompt = json.loads(req.data)["prompt"]
        prompts.append(prompt)
        return io.BytesIO(
            json.dumps(
                {
                    "response": json.dumps(
                        {
                            "edits": [
                                {
                                    "file": "src/config.py",
                                    "first": 1,
                                    "last": 1,
                                    "replacement": "VALUE = 2",
                                }
                            ]
                        }
                    ),
                    "prompt_eval_count": 42,
                    "eval_count": 1,
                }
            ).encode()
        )

    monkeypatch.setattr(generation_cache, "urlopen", response)
    args = (tmp_path, "value", "config", "", "model", tmp_path / "cache")
    assert public_solver.solve(*args)["edit_status"] == "invalid_edit"
    assert public_solver.solve(*args, extra=extra, read_window=str)["edit_status"] == "edited"
    assert "src/config.py\n1|VALUE = 1" in prompts[-1]
    assert target.read_text("utf8") == "VALUE = 2\n"
    with pytest.raises(CodingMemoryValidationError, match="current allowed"):
        public_solver.solve(*args, extra=extra, read_window=str)


def test_full_read_does_not_gain_a_separator_token(monkeypatch):
    from types import SimpleNamespace

    from benchmarks.coding import source_read_trials
    from dmsa.errors import DMSAError

    class CharacterCodec:
        def encode(self, text):
            return SimpleNamespace(ids=list(text))

    monkeypatch.setattr(source_read_trials, "window", lambda codec, text: text + "\n")
    full = "x" * source_read_trials.BUDGET
    assert source_read_trials.read_window(CharacterCodec(), full) == full
    with pytest.raises(DMSAError, match="exceeded"):
        source_read_trials.read_window(CharacterCodec(), full + "x")


def test_read_comparison_reports_missing_tests_separately():
    from benchmarks.coding.source_read_report import counts

    rows = [
        {"exit": exits}
        for exits in (
            {"a": 1, "b": 0},
            {"a": 0, "b": 1},
            {"a": 0, "b": 0},
            {"a": 2, "b": 1},
            {"a": 0},
        )
    ]
    assert counts(rows, "a", "b") == {
        "pairs": 3,
        "left_pass": 2,
        "right_pass": 2,
        "rescued": 1,
        "harmed": 1,
        "unchanged": 1,
    }


def test_public_add_search_points_to_current_source_not_the_old_patch():
    from dmsa.memory import CodingMemory, SourceMessage

    memory = CodingMemory(":memory:")
    fence = chr(96) * 3
    try:
        memory.add(
            "patch",
            "u",
            "s",
            [
                SourceMessage("user", "refresh value returns stale price"),
                SourceMessage(
                    "assistant",
                    f"{fence}py path=src/b.py\nclass Ledger:\n"
                    f"    def refresh(self):\n        return tenant_value\n{fence}",
                ),
                SourceMessage("tool", "tests/test_b.py::test_value PASSED"),
            ],
        )
        hits = memory.search("refresh value", "u", 3)
        reader = SourceReader(
            dict.fromkeys(
                ("src/a.py", "src/b.py"),
                "class Ledger:\n    def refresh(self):\n        return current_value",
            )
        )
        evidence = "\n".join(h.content for h in hits)
        extra = reader.read("refresh value", evidence, {}, token_count=len)
        assert extra is not None
        assert extra.path == "src/b.py"
        assert "return current_value" in extra.text
        assert "tenant_value" not in extra.text
    finally:
        memory.close()


def test_count_real_changes_inside_a_multiline_edit():
    from benchmarks.coding.source_read_report import changed_lines

    original = ["before", "one", "two", "after"]
    edit = {"first": 2, "last": 3}
    assert changed_lines({**edit, "replacement": "one\ntwo"}, original) == set()
    assert changed_lines({**edit, "replacement": "changed\ntwo"}, original) == {2}
    assert changed_lines({**edit, "replacement": "one\ntwo\nnew"}, original) == {3}


def test_explicit_symbol_window_never_crosses_into_a_neighbor():
    reader = SourceReader({"p.py": "def one():\n    return 'first'\n\ndef two():\n    return 2"})
    target = ("p.py", "two")
    result = reader.read("first", "", {}, token_count=len, target=target)
    assert result is not None
    assert result.first == 4
    assert result.lines == ("def two():", "    return 2")
    assert reader.read("first", "", {}, token_count=len, target=("p.py", "gone")) is None
    assert reader.read("first", "", {"p.py": {4, 5}}, token_count=len, target=target) is None
