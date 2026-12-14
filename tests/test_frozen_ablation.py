"""对比组只换一个变量；补读只允许父提交和真正展示过的行。"""

import json
from types import SimpleNamespace

import pytest

from benchmarks.coding import public_solver
from benchmarks.coding.chain_read import targeted
from benchmarks.coding.public_cases import parent_test
from dmsa.memory import CodingMemoryValidationError, SourceReader


@pytest.mark.parametrize(
    ("limit", "calls"),
    [(256, [256, 256]), (384, [384, 128]), (512, [512]), (768, [768]), (1024, [1024])],
)
def test_explicit_budget_and_final_json(tmp_path, monkeypatch, limit, calls):
    observed = []

    def generate(prompt, model, cache, n):
        observed.append(n)
        answer = "{" if len(observed) == 1 else '{"edits":[]}'
        return "id", {"response": answer, "eval_count": 10, "prompt_eval_count": 12}

    monkeypatch.setattr(public_solver, "_generate", generate)
    row = public_solver.solve(
        tmp_path, "x", "pkg", "", "model", tmp_path, repair=True, first_limit=limit
    )
    assert observed == calls
    assert not row["first_complete"]
    assert row["final_complete"] == (limit < 512)
    assert row["edit_status"] == ("abstained" if limit < 512 else "invalid_edit")


def test_unsupported_first_limit_is_rejected(tmp_path):
    with pytest.raises(CodingMemoryValidationError):
        public_solver.solve(
            tmp_path, "x", "pkg", "", "model", tmp_path, repair=True, first_limit=640
        )


def test_read_uses_unseen_backend_and_readonly_test(tmp_path, monkeypatch):
    import benchmarks.coding.chain_read as routing

    for name, body in (
        ("pkg/api.py", "def wrapper(): return 4"),
        ("pkg/impl.py", "def total(): return 4"),
        ("tests/test_api.py", "def test_wrapper(): assert True"),
    ):
        f = tmp_path / name
        f.parent.mkdir(exist_ok=True)
        f.write_text(body, encoding="utf8")
    monkeypatch.setattr(routing, "excerpts", lambda *_: {"pkg/api.py": "1|def wrapper(): return 4"})
    tag = " @" + "a" * 64
    chain = (
        "[history-chain]\nentry=pkg/api.py::wrapper"
        + tag
        + "\nimplementation=pkg/impl.py::total"
        + tag
        + "\npatch_check=tests/test_api.py::test_wrapper PASSED"
        + tag
        + "\n"
    )
    tok = SimpleNamespace(encode=lambda s: SimpleNamespace(ids=s.split()))
    reads, audit = targeted(tmp_path, "pkg", "wrapper", chain, 2, tok)
    assert audit == {"entry": "already_shown", "implementation": "delivered", "test": "delivered"}
    assert [r.path for r in reads] == ["pkg/impl.py", "tests/test_api.py"]
    reply = json.dumps(
        {"edits": [{"file": "tests/test_api.py", "first": 1, "last": 1, "replacement": "pass"}]}
    )
    monkeypatch.setattr(
        public_solver,
        "_generate",
        lambda *_: ("h", {"response": reply, "eval_count": 3, "prompt_eval_count": 1}),
    )
    result = public_solver.solve(
        tmp_path,
        "wrapper",
        "pkg",
        "",
        "m",
        tmp_path,
        extra=reads[0],
        second=reads[1],
        read_window=str,
    )
    assert result["edit_status"] == "invalid_edit"
    assert (tmp_path / "tests/test_api.py").read_text("utf8") == "def test_wrapper(): assert True"
    assert parent_test(tmp_path, "tests/../pkg/api.py") is None


def test_target_state_distinguishes_missing_visible_partial():
    reader = SourceReader({"p.py": "def a():\n    return 1\n"})
    assert reader.target_status(("p.py", "b"), {}) == "missing"
    assert reader.target_status(("p.py", "a"), {"p.py": {1}}) == "unseen"
    assert reader.target_status(("p.py", "a"), {"p.py": {1, 2}}) == "already_shown"


def test_redefined_target_is_ambiguous_in_current_checkout():
    reader = SourceReader({"p.py": "def f(): return 1\ndef f(): return 2\n"})
    assert reader.target_status(("p.py", "f"), {}) == "missing"
    assert reader.read("f", "", {}, target=("p.py", "f"), token_count=len) is None
