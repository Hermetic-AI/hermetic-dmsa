"""contrast_two_phase 单元测试：判定解析、解决点选择、升级拼装与落盘。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from benchmarks.coding.contrast_two_phase import (
    plan_upgrades,
    resolve_check,
    states_of,
    upgrade,
    upgrade_receipt,
)
from dmsa.errors import DMSAError


def test_states_of_parses_verdict_lines() -> None:
    content = "tests/test_a.py::test_x PASSED\r\n1 passed in 0.1s\r\n"
    assert states_of(content) == {"tests/test_a.py::test_x": "PASSED"}


def test_resolve_check_prefers_latest_passed() -> None:
    states = {
        "aaa": {"tests/t.py::test_x": "PASSED"},
        "bbb": {"tests/t.py::test_x": "FAILED"},
        "ccc": {"tests/t.py::test_x": "PASSED"},
    }
    assert resolve_check(["aaa", "bbb", "ccc"], states, "tests/t.py::test_x") == (
        "ccc",
        "PASSED",
        False,
    )


def test_resolve_check_falls_back_to_tip_state() -> None:
    states = {"aaa": {"t.py::test_x": "FAILED"}, "bbb": {"t.py::test_x": "FAILED"}}
    assert resolve_check(["aaa", "bbb"], states, "t.py::test_x") == (
        "bbb",
        "FAILED",
        True,
    )
    assert resolve_check(["aaa"], states, "t.py::none") is None


def test_plan_upgrades_separates_repos() -> None:
    chains = [
        {"repo": "r1", "shas": ["a1", "a2"], "checks": ["t.py::c1"]},
        {"repo": "r2", "shas": ["b1", "b2"], "checks": ["t.py::c1"]},
    ]
    states = {
        "a1": {"t.py::c1": "FAILED"},
        "a2": {"t.py::c1": "PASSED"},
        "b1": {"t.py::c1": "PASSED"},
        "b2": {"t.py::c1": "FAILED"},
    }
    got = plan_upgrades(chains, states)
    assert got["r1"]["t.py::c1"] == ("a2", "PASSED", False)
    assert got["r2"]["t.py::c1"] == ("b1", "PASSED", False)


def test_upgrade_receipt_builds_task_phase() -> None:
    entries = [{"phase": "revision", "role": "tool", "content": "t.py::c1 FAILED\r\n"}]
    task = {"t.py::c1": ("fix1", "PASSED", False), "t.py::c2": ("tip", "FAILED", True)}
    upgraded = upgrade_receipt(entries, task)
    assert [e["phase"] for e in upgraded] == ["revision", "task"]
    assert upgraded[1]["content"] == "t.py::c1 PASSED\nt.py::c2 FAILED\r\n"
    meta = json.loads(upgraded[1]["resolution_of"])
    assert meta == {"t.py::c1": ["fix1", False], "t.py::c2": ["tip", True]}
    assert upgrade_receipt(upgraded, task) == upgraded


def test_upgrade_writes_v2_and_never_overwrites(tmp_path: Path) -> None:
    lab = tmp_path / "lab"
    cache = lab / "historical-tests" / "r1"
    cache.mkdir(parents=True)
    (cache / "a1.json").write_text(
        json.dumps(
            [{"phase": "revision", "role": "tool", "content": "t.py::c1 FAILED\r\n"}]
        ),
        encoding="utf8",
    )
    (cache / "keep.json").write_text(
        json.dumps(
            [
                {"phase": "revision", "role": "tool", "content": "t.py::c1 PASSED\r\n"},
                {"phase": "task", "role": "tool", "content": "t.py::c1 PASSED\r\n"},
            ]
        ),
        encoding="utf8",
    )
    manifest = tmp_path / "manifest.json"
    manifest.write_text(
        json.dumps(
            {
                "chains": [
                    {"repo": "r1", "shas": ["a1", "a2"], "checks": ["t.py::c1"]}
                ]
            }
        ),
        encoding="utf8",
    )
    out = lab / "historical-tests-v2"
    result = upgrade(lab, manifest, out)
    assert result["upgraded"] == ["r1/a1.json"]
    assert result["copied_verbatim"] == ["r1/keep.json"]
    upgraded = json.loads((out / "r1" / "a1.json").read_text("utf8"))
    assert [e["phase"] for e in upgraded] == ["revision", "task"]
    with pytest.raises(DMSAError):
        upgrade(lab, manifest, out)
