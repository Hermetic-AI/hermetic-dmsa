"""contrast_arms 单元测试：等长口径、臂对分类与端到端预检。"""

from __future__ import annotations

import json
from pathlib import Path

from benchmarks.coding.contrast_arms import arm_pairs, build, equal_length
from benchmarks.coding.contrast_mining import Observation

LINE = "tests/test_mod.py::test_a"


def _obs(sha: str, state: str) -> Observation:
    return Observation(sha, 0, "revision", state, f"{LINE} {state}")


def test_equal_length_uses_five_percent_tolerance() -> None:
    assert equal_length("a" * 100, "a" * 105)
    assert not equal_length("a" * 100, "a" * 110)
    assert not equal_length("", "")


def test_arm_pairs_split_by_state_and_length() -> None:
    members = [
        _obs("aaaa", "FAILED"),
        _obs("bbbb", "PASSED"),
        _obs("cccc", "PASSED"),
        Observation("dddd", 0, "revision", "PASSED", f"{LINE} PASSED with padding"),
    ]
    arm3, arm4 = arm_pairs(members)
    assert {(p[0].sha, p[1].sha) for p in arm3} == {("aaaa", "bbbb"), ("aaaa", "cccc")}
    assert [(p[0].sha, p[1].sha) for p in arm4] == [("bbbb", "cccc")]


def test_build_measures_both_arms(tmp_path: Path) -> None:
    lab = tmp_path / "lab"
    cache = lab / "historical-tests" / "demo"
    cache.mkdir(parents=True)
    for sha, state in (("aaaa", "FAILED"), ("bbbb", "PASSED"), ("cccc", "PASSED")):
        (cache / f"{sha}.json").write_text(
            json.dumps(
                [
                    {
                        "phase": "revision",
                        "role": "tool",
                        "content": f"{LINE} {state}\n1 test in 0.1s",
                    }
                ]
            ),
            encoding="utf8",
        )
    payload = build(lab, lab / "historical-tests")
    assert payload["official_score"] is None
    assert payload["arms"]["arm3"]["pairs"] == 2
    assert payload["arms"]["arm4"]["pairs"] == 1
    assert len(payload["pairs"]) == 3
    assert set(payload) >= {"arm3_minus_arm4_notes_gt_zero", "caveats"}
