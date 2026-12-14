"""支持边生命周期报表的结构、指标口径与空输入异常路径。"""

import pytest

from benchmarks.vertical.fact_support_lifecycle import CASES, build
from dmsa.errors import DMSAError


def test_fixture_replay_measures_support_lifecycle():
    payload = build()
    assert payload["official_score"] is None
    results = payload["results"]
    assert results["queries"] == 5
    assert results["as_of_accuracy"] == 1.0
    assert results["stale_fact_misreturn_rate"] == 0.0
    assert results["correct_expectations"] == "4/4"
    assert results["misreturns"] == "0/1"
    assert not any(row["stale_misreturn"] for row in payload["rows"])


def test_rows_carry_phases_and_stale_hidden():
    payload = build()
    rows = payload["rows"]
    stale = next(
        row
        for row in rows
        if row["case"] == "unique_strong_support_stale" and row["phase"] == "final"
    )
    assert stale["expect"] == ""
    assert stale["forbidden"] == ["paris"]
    assert not stale["returned"]
    seeded = next(
        row
        for row in rows
        if row["case"] == "unique_strong_support_stale" and row["phase"] == "seeded"
    )
    assert seeded["correct"]
    assert any(row["case"] == "repromote_restores_derived" for row in rows)


def test_empty_cases_raise():
    with pytest.raises(DMSAError):
        build(())
    assert len(CASES) == 4
