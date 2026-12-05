"""验证参照历史的选择、探针真实输入、候选回滚与第二稿预算。"""

import json

import pytest

from benchmarks.coding import public_solver
from benchmarks.coding.behavior_check import BehaviorCheck
from benchmarks.coding.behavior_history import anchored, eligible, observe, reference


def test_anchor_rejects_dead_or_unrelated_assertions(tmp_path):
    folder = tmp_path / "tests"
    folder.mkdir()
    path = folder / "test_x.py"
    node = "tests/test_x.py::test_input"
    source = (
        "def test_input():\n    seen=[]\n    def run(x):\n        seen.append(x)\n"
        "    s=blinker.Signal()\n    s.connect(run, sender=99)\n"
        "    s.send(99)\n    assert len(seen)==1\n"
    )
    path.write_text(source, encoding="utf8")
    assert anchored(tmp_path, node)
    for bad in (
        source.replace("assert len(seen)==1", "assert True"),
        source.replace("s.send(99)", "if False: s.send(99)"),
        source.replace("s.connect(run,", "s.connect(other,"),
    ):
        path.write_text(bad, encoding="utf8")
        assert not anchored(tmp_path, node)


def test_current_and_two_older_versions_must_agree_independently(tmp_path):
    def sample(n):
        return {"observation": {"callbacks": {"int.equal_distinct": n}}}

    rows = [sample(n) for n in (0, 0, 0, 1, 1)]
    assert reference(rows) is rows[3]
    assert reference([rows[0], rows[3], *rows[2:]]) is None
    assert reference(rows[:-1]) is None
    assert not eligible(tmp_path / "blinker", "add new sender identity behavior")


def test_probe_uses_runtime_distinct_inputs_and_observed_helper(tmp_path):
    pkg = tmp_path / "src" / "blinker"
    pkg.mkdir(parents=True)
    path = pkg / "__init__.py"
    src = (
        "def key(x): return id(x)\nclass Signal:\n"
        "    def connect(self,fn,sender,weak): self.key=key(sender); self.fn=fn\n"
        "    def send(self,sender):\n        if key(sender)==self.key: self.fn(sender)\n"
    )
    path.write_text(src, encoding="utf8")
    base = observe(tmp_path)
    assert base["callbacks"]["int.equal_distinct"] == 0
    assert base["callbacks"]["object.same"] == 1
    assert base["keys"]["int.equal_distinct"] == "address"
    path.write_text(
        src.replace("return id(x)", "return x if isinstance(x,(int,str)) else id(x)"),
        encoding="utf8",
    )
    result = observe(tmp_path)
    assert result["callbacks"]["int.equal_distinct"] == 1
    assert result["callbacks"]["str.equal_distinct"] == 1
    assert result["callbacks"]["int.unequal"] == 0
    assert result["keys"]["str.equal_distinct"] == "value"


@pytest.mark.parametrize("second_ok", [True, False])
def test_behavior_failure_retries_from_pristine_source_without_extra_budget(
    tmp_path, monkeypatch, second_ok
):
    path = tmp_path / "src" / "p.py"
    path.parent.mkdir()
    path.write_text("def price():\n    return 0\n", encoding="utf8")
    calls = []

    def gen(prompt, model, cache, limit):
        assert path.read_text("utf8").endswith("return 0\n")
        if calls:
            assert "expected 2, got 1" in prompt
        change = 2 if calls and second_ok else 1
        calls.append(limit)
        body = {
            "edits": [
                {"file": "src/p.py", "first": 2, "last": 2, "replacement": f"    return {change}"}
            ]
        }
        return "key", {"response": json.dumps(body), "eval_count": 23, "prompt_eval_count": 45}

    def check(stage):
        (stage / "probe-marker").write_text("ran", encoding="utf8")
        return (
            ""
            if (stage / "src/p.py").read_text("utf8").endswith("return 2\n")
            else "expected 2, got 1"
        )

    monkeypatch.setattr(public_solver, "_generate", gen)
    res = public_solver.solve(
        tmp_path,
        "price",
        "p",
        "",
        "model",
        tmp_path,
        first_limit=256,
        repair=True,
        behavior=BehaviorCheck(check),
    )
    assert calls == [256, 256]
    assert res["initial_status"] == "behavior_mismatch"
    assert res["edit_status"] == ("edited" if second_ok else "behavior_mismatch")
    assert path.read_text("utf8").endswith("return 2\n" if second_ok else "return 0\n")
    assert not (tmp_path / "probe-marker").exists()
