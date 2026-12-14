"""独立队列 oracle 标注准入判定的测试：正常、异常与边界。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from benchmarks.coding.oracle_gate import SLICES, admit, bind

RESULTS = Path(__file__).resolve().parents[1] / "benchmarks" / "results"
requires_labels = pytest.mark.skipif(
    not (RESULTS / "oracle-labels-1205.json").is_file(),
    reason="冻结标注结果未随仓库检出",
)


def _row(**overrides):
    base = {
        "repo": "markupsafe",
        "task": "0b6bee071fbd8d3171fb1ac4fb669baace808438",
        "kind": "bug",
        "noise": "relevant",
        "status": "labelled",
        "oracle_ids": ["a"],
        "control_ids": ["b"],
        "char_length_within_5pct": True,
        "count_length_diff_ratio": 0.0,
        "n_char_matched_alternatives": 1,
    }
    base.update(overrides)
    return base


def test_admit_accepts_equal_length_labelled_row() -> None:
    """字符等长且已标注的行应被等长对照档接纳。"""
    decision = admit(_row())
    assert decision["admissible_for_equal_length_control"] is True
    assert decision["reason"] == "admitted"


def test_admit_rejects_row_without_control_group() -> None:
    """只有 oracle 没有对照组的行不得进任何对照档。"""
    decision = admit(_row(status="oracle_only"))
    assert decision["admissible_for_equal_length_control"] is False
    assert decision["admissible_for_count_length_control"] is False
    assert decision["reason"] == "no_control_group_labelled"


def test_admit_blocks_char_mismatch_that_count_matches() -> None:
    """条数等长但字符超差的行只能进条数档，不得算等长对照。"""
    decision = admit(_row(char_length_within_5pct=False, count_length_diff_ratio=0.05))
    assert decision["admissible_for_equal_length_control"] is False
    assert decision["admissible_for_count_length_control"] is True
    assert decision["reason"] == "blocked_char_length_out_of_tolerance"


def test_admit_blocks_when_both_lengths_mismatch() -> None:
    """条数与字符都超差的行两档都不得进。"""
    decision = admit(_row(char_length_within_5pct=False, count_length_diff_ratio=0.5))
    assert decision["admissible_for_equal_length_control"] is False
    assert decision["admissible_for_count_length_control"] is False


def test_bind_reports_every_slice_and_refuses_overclaim() -> None:
    """折算结果必须覆盖四个子项，且 claims 只列真正可采纳的 item。"""
    labels = {"cases": [_row(), _row(noise="noisy", char_length_within_5pct=False)]}
    report = bind(labels)
    assert set(report["per_slice"]) == set(SLICES)
    assert report["n_admissible_equal_length"] == 1
    assert report["n_blocked"] == 1
    assert len(report["claims"]["equal_length_control_supported_for"]) == 1
    assert report["claims"]["equal_length_control_unavailable_for"][0].endswith(
        "blocked_char_length_out_of_tolerance"
    )


@requires_labels
def test_bind_reflects_frozen_label_result() -> None:
    """与已落盘的标注结果对账：等长可采纳数必须等于其中 char_length_within_5pct 的个数。"""
    labels = json.loads((RESULTS / "oracle-labels-1205.json").read_text("utf8"))
    report = bind(labels)
    expected = sum(1 for case in labels["cases"] if case.get("char_length_within_5pct"))
    assert report["n_admissible_equal_length"] == expected
    assert report["n_admissible_equal_length"] + report["n_blocked"] == report["n_items"]
