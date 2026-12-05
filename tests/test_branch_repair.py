"""验证模型两侧复写旧表达式时的有限候选、实验对照和回滚。"""

import json

import pytest

from benchmarks.coding.behavior_check import BehaviorCheck
from benchmarks.coding.branch_repair import branch_variants
from dmsa.errors import DMSAError

SOURCE = "def choose(item, flag):\n    return wrap(item)\n"
PATH = "choose.py"
SHOWN = {PATH: "2|    return wrap(item)"}
SAME = "return wrap(item) if flag else wrap(item)"


def answer(replacement):
    return json.dumps(
        {"edits": [{"file": PATH, "first": 2, "last": 2, "replacement": "    " + replacement}]}
    )


@pytest.mark.parametrize(
    "branch",
    [
        SAME,
        "if flag:\n        return wrap(item)\n    else:\n        return wrap(item)",
        "if flag:\n        return wrap(item)\n    return wrap(item)",
    ],
)
def test_unique_winner_uses_the_existing_inputs_and_keeps_the_guard(tmp_path, branch):
    path = tmp_path / PATH
    path.write_text(SOURCE, encoding="utf8")

    def observe(root):
        scope = {"wrap": lambda item: ("wrapped", item)}
        exec((root / PATH).read_text("utf8"), scope)
        return (
            ""
            if (scope["choose"](7, True), scope["choose"](7, False)) == (7, ("wrapped", 7))
            else "wrong pair"
        )

    gate = BehaviorCheck(observe, branch_mode="repair")
    assert gate.apply(tmp_path, SHOWN, answer(branch)) == ("edited", "")
    assert [(r["trial"], r["status"]) for r in gate.attempts] == [
        ("model", "mismatch"),
        ("parent", "mismatch"),
        ("true", "passed"),
        ("false", "mismatch"),
        ("confirm", "passed"),
    ]
    assert path.read_text("utf8") == SOURCE.replace(
        "return wrap(item)", "return item if flag else wrap(item)"
    )


@pytest.mark.parametrize(
    ("observations", "trials"),
    [
        (["bad", "different"], 2),
        (["bad", "bad", "", ""], 4),
        (["bad", "bad", "bad", "bad"], 4),
        (["bad", "bad", "", "bad", "bad"], 5),
        (["bad", "bad", "", None], 4),
    ],
)
def test_inconclusive_or_unstable_probe_leaves_original_intact(tmp_path, observations, trials):
    file = tmp_path / PATH
    file.write_text(SOURCE, "utf8")
    readings = iter(observations)

    def check(_):
        value = next(readings)
        if value is None:
            raise DMSAError("fixture unavailable")
        return value

    gate = BehaviorCheck(check, branch_mode="repair")
    status, feedback = gate.apply(tmp_path, SHOWN, answer(SAME))
    assert status == "behavior_mismatch"
    assert "Both branches" in feedback
    assert len(gate.attempts) == trials
    assert file.read_text("utf8") == SOURCE


@pytest.mark.parametrize(
    ("replacement", "diagnosed"),
    [
        ("return wrap(item) if flag else item", False),
        ("return other(item) if flag else other(item)", False),
        ("return wrap(item) if touch() else wrap(item)", True),
        ("return (wrap(item) if (flag := choose(item)) else wrap(item))", True),
    ],
)
def test_other_patch_shapes_are_left_to_the_solver(tmp_path, replacement, diagnosed):
    (tmp_path / PATH).write_text(SOURCE, "utf8")
    explanation, variants = branch_variants(tmp_path, answer(replacement))
    assert bool(explanation) == diagnosed
    assert variants == {}


def test_modes_preserve_the_original_model_repair_opportunity(tmp_path):
    (tmp_path / PATH).write_text(SOURCE, "utf8")
    for mode in ("off", "explain"):
        gate = BehaviorCheck(lambda _: "mismatch", branch_mode=mode)
        status, feedback = gate.apply(tmp_path, SHOWN, answer(SAME))
        assert status == "behavior_mismatch"
        assert ("Both branches" in feedback) == (mode == "explain")
        assert len(gate.attempts) == 1
    edits = json.loads(answer(SAME))["edits"]
    assert branch_variants(tmp_path, json.dumps({"edits": edits * 2})) == ("", {})
    gate = BehaviorCheck(lambda _: "", branch_mode="repair")
    assert gate.apply(tmp_path, {}, answer(SAME))[0] == "invalid_edit"
    assert (tmp_path / PATH).read_text("utf8") == SOURCE
