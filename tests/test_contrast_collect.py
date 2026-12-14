"""对照语料批量采集器的测试：解析、判定聚合与真实 git 端到端."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from benchmarks.coding.contrast_collect import collect
from benchmarks.coding.contrast_corpus import mine
from benchmarks.coding.contrast_runs import (
    check_states,
    parse_files,
    parse_log,
    receipt_content,
    receipt_entries,
)


def test_parse_log_and_files_roundtrip():
    log = "aaa1\tRevert \"X\"\x1fThis reverts commit bbb2.\x1e\nbbb2\tX\x1f\x1e"
    commits = parse_log(log)
    assert [c.sha for c in commits] == ["aaa1", "bbb2"]
    assert commits[0].subject == 'Revert "X"'
    assert "This reverts commit" in commits[0].body
    text = "COMMIT aaa1\n\ntests/test_a.py\nsrc/a.py\n\nCOMMIT bbb2\n\ntests/test_a.py\n"
    assert parse_files(text) == {
        "aaa1": ("tests/test_a.py", "src/a.py"),
        "bbb2": ("tests/test_a.py",),
    }


def test_check_states_aggregates_params_and_skips():
    output = (
        "tests/test_a.py::test_x[a] FAILED [10%]\n"
        "tests/test_a.py::test_x[b] PASSED [20%]\n"
        "tests/test_a.py::test_y SKIPPED [30%]\n"
        "tests/test_a.py::test_z XFAIL [40%]\n"
        "tests/test_a.py::test_w XPASS [50%]\n"
        "tests/test_a.py::test_s[a b c] PASSED [60%]\n"
        "2 passed, 1 failed in 0.10s\n"
    )
    states = check_states(
        output,
        ["tests/test_a.py::test_x", "tests/test_a.py::test_y",
         "tests/test_a.py::test_z", "tests/test_a.py::test_w", "tests/test_a.py::test_absent",
         "tests/test_a.py::test_s"],
    )
    assert states == {
        "tests/test_a.py::test_x": "FAILED",
        "tests/test_a.py::test_z": "FAILED",
        "tests/test_a.py::test_w": "PASSED",
        "tests/test_a.py::test_s": "PASSED",
    }


def test_receipt_content_keeps_verdict_lines_and_summary():
    content = receipt_content(
        {"tests/test_a.py::test_y": "PASSED", "tests/test_a.py::test_x": "FAILED"},
        "irrelevant\n2 passed, 1 failed in 0.10s\n",
    )
    lines = content.strip().splitlines()
    assert lines[0] == "tests/test_a.py::test_x FAILED"
    assert lines[1] == "tests/test_a.py::test_y PASSED"
    assert lines[2] == "2 passed, 1 failed in 0.10s"
    entries = receipt_entries(content)
    assert entries == [{"phase": "revision", "role": "tool", "content": content}]


def _git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *args],
        check=True,
        capture_output=True,
    )


def _lab(tmp_path: Path) -> Path:
    lab = tmp_path / "lab"
    source = lab / "sources" / "demo"
    (lab / "historical-tests").mkdir(parents=True)
    source.mkdir(parents=True)
    _git(source, "init", "-q")
    tests = source / "tests"
    tests.mkdir()
    (tests / "test_flip.py").write_text("def test_flip():\n    assert True\n", "utf8")
    _git(source, "add", ".")
    _git(source, "commit", "-q", "-m", "ok baseline")
    (tests / "test_flip.py").write_text("def test_flip():\n    assert False\n", "utf8")
    _git(source, "add", ".")
    _git(source, "commit", "-q", "-m", "Remove feature guard")
    _git(source, "revert", "--no-edit", "HEAD")
    return lab


def test_collect_end_to_end_writes_real_receipts_and_finds_group(tmp_path: Path):
    lab = _lab(tmp_path)
    payload = collect(lab, sys.executable, repos=["demo"])
    assert payload["official_score"] is None
    assert len(payload["receipts_written"]) == 2
    assert payload["errors"] == []
    states = {row["sha"]: row["states"] for row in payload["runs"]}
    by_state = sorted(next(iter(v.values())) for v in states.values())
    assert by_state == ["FAILED", "PASSED"]
    for name in payload["receipts_written"]:
        entries = json.loads(Path(name).read_text("utf8"))
        assert entries[0]["phase"] == "revision"
        assert "tests/test_flip.py::test_flip" in entries[0]["content"]
    groups, _ = mine(lab / "historical-tests")
    assert len(groups) == 1
    assert groups[0].check == "tests/test_flip.py::test_flip"
    assert sorted({m.state for m in groups[0].entries}) == ["FAILED", "PASSED"]
    again = collect(lab, sys.executable, repos=["demo"])
    assert again["receipts_written"] == []
    assert len(again["receipts_kept"]) == 2


def test_collect_list_mode_runs_nothing(tmp_path: Path):
    lab = _lab(tmp_path)
    payload = collect(lab, sys.executable, repos=["demo"], dry_run=True)
    assert payload["runs"] == []
    assert payload["receipts_written"] == []
    assert payload["chains"][0]["checks"] == ["tests/test_flip.py::test_flip"]
