"""对照语料基准（benchmarks/coding/contrast_corpus.py）的最小回归测试。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from benchmarks.coding.contrast_corpus import build, mine
from dmsa.errors import DMSAError


def _write_cache(lab: Path) -> None:
    cache = lab / "historical-tests" / "demo"
    cache.mkdir(parents=True)
    (cache / "aaaa.json").write_text(
        json.dumps(
            [
                {
                    "phase": "revision",
                    "role": "tool",
                    "content": "tests/test_mod.py::test_a FAILED\n1 failed in 0.1s",
                },
                {
                    "phase": "task",
                    "role": "tool",
                    "content": "tests/test_mod.py::test_a PASSED\n1 passed in 0.1s",
                },
            ]
        ),
        encoding="utf8",
    )
    (cache / "bbbb.json").write_text(
        json.dumps(
            [
                {
                    "phase": "revision",
                    "role": "tool",
                    "content": "tests/test_mod.py::test_a PASSED\n1 passed in 0.1s",
                },
                {
                    "phase": "task",
                    "role": "tool",
                    "content": "tests/test_mod.py::test_a PASSED\n1 passed in 0.1s",
                },
            ]
        ),
        encoding="utf8",
    )
    (cache / "cccc.json").write_text(
        json.dumps(
            [
                {
                    "phase": "revision",
                    "role": "tool",
                    "content": "tests/test_mod.py::test_b FAILED\n1 failed in 0.1s",
                },
                {
                    "phase": "task",
                    "role": "tool",
                    "content": "tests/test_mod.py::test_b PASSED\n1 passed in 0.1s",
                },
            ]
        ),
        encoding="utf8",
    )


def test_contrast_corpus_measures_availability_and_notes(tmp_path: Path) -> None:
    lab = tmp_path / "lab"
    _write_cache(lab)
    payload = build(lab)
    assert payload["official_score"] is None
    assert payload["results"]["groups_contrast_available"] >= 1
    assert payload["results"]["triggered"] == 1
    assert payload["results"]["notes_total"] > 0
    assert payload["results"]["notes_gt_zero_cases"] == 1
    assert payload["results"]["zero_output"] == 0
    assert payload["results"]["measurement"]["recount_matches_recorded"] is True
    assert any("local proxy" in caveat or "本地代理" in caveat for caveat in payload["caveats"])


def test_rows_and_groups_carry_real_evidence(tmp_path: Path) -> None:
    lab = tmp_path / "lab"
    _write_cache(lab)
    payload = build(lab)
    group = next(g for g in payload["groups"] if g["check"].endswith("::test_a"))
    assert group["states"] == ["FAILED", "PASSED"]
    assert group["shas"] == ["aaaa", "bbbb"]
    assert {"sha": "aaaa", "state": "FAILED", "line": "tests/test_mod.py::test_a FAILED"} in (
        group["evidence"]
    )
    assert {"sha": "bbbb", "state": "PASSED", "line": "tests/test_mod.py::test_a PASSED"} in (
        group["evidence"]
    )
    by_sha = {row["sha"]: row for row in payload["rows"]}
    assert by_sha["aaaa"]["patch_path"] == "mod.py"
    assert by_sha["aaaa"]["patch_provenance"] == "revision-marker"
    notes = payload["cases"][0]["discriminator"]["notes"]
    assert any("same check=tests/test_mod.py::test_a" in note for note in notes)


def test_mine_counts_intra_revision_flips(tmp_path: Path) -> None:
    lab = tmp_path / "lab"
    _write_cache(lab)
    groups, stats = mine(lab / "historical-tests")
    assert stats["files"] == 3
    assert stats["intra_revision_flip_checks"] == 2
    assert len(groups) == 1
    assert groups[0].check == "tests/test_mod.py::test_a"
    assert groups[0].entry_index == 0


def test_empty_groups_raise(tmp_path: Path) -> None:
    lab = tmp_path / "lab"
    (lab / "historical-tests").mkdir(parents=True)
    with pytest.raises(DMSAError):
        build(lab)
