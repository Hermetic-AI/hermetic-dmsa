"""观测生命周期报表的结构、指标口径与空输入异常路径。"""

import pytest

from benchmarks.vertical.observation_lifecycle import CASES, build
from dmsa.errors import DMSAError


def test_fixture_replay_measures_observation_lifecycle():
    payload = build()
    assert payload["official_score"] is None
    results = payload["results"]
    assert results["queries"] == 7
    assert results["as_of_accuracy"] == 1.0
    assert results["stale_observation_misreturn_rate"] == 0.0
    assert results["misreturns"] == "0/4"
    assert results["correct_expectations"] == "3/3"


def test_rows_carry_expect_forbidden_and_returned_evidence():
    payload = build()
    for row in payload["rows"]:
        if row["expect"]:
            assert row["expect"] in row["returned"]
        if row["forbidden"]:
            assert not row["stale_misreturn"]
    revoked = next(r for r in payload["rows"] if r["phase"] == "revoked")
    assert revoked["returned"] == ""
    repromoted = next(r for r in payload["rows"] if r["phase"] == "repromoted")
    assert repromoted["expect"] in repromoted["returned"]


def test_empty_cases_raise():
    with pytest.raises(DMSAError):
        build(())
    assert len(CASES) == 4
