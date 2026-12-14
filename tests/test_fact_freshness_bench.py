"""事实新鲜度报表的结构、指标口径与空输入异常路径。"""

import pytest

from benchmarks.vertical.fact_freshness import CASES, build
from dmsa.errors import DMSAError


def test_fixture_replay_measures_freshness():
    payload = build()
    assert payload["official_score"] is None
    results = payload["results"]
    assert results["queries"] == 10
    assert results["as_of_accuracy"] == 1.0
    assert results["stale_fact_misreturn_rate"] == 0.0
    assert results["misreturns"] == "0/7"
    assert all(row["correct"] for row in payload["rows"])
    assert not any(row["stale_misreturn"] for row in payload["rows"])


def test_rows_carry_expect_forbidden_and_returned_evidence():
    payload = build()
    moves = [
        row for row in payload["rows"] if row["case"] == "undated_move_revokes_older"
    ]
    assert {row["expect"] for row in moves} == {"paris", "rome"}
    assert all(row["returned"] for row in moves)
    window = next(
        row
        for row in payload["rows"]
        if row["case"] == "temporary_window_overlay" and row["valid_at"] == "2026-08-01"
    )
    assert window["expect"] == "seoul"
    assert window["forbidden"] == ["tokyo"]


def test_empty_cases_raise():
    with pytest.raises(DMSAError):
        build(())
    assert len(CASES) == 6
