"""信任权重配对回放基准的结构与判别力回归测试。"""

from __future__ import annotations

from typing import Any

import pytest

from benchmarks.coding.trust_replay import BASELINE_WEIGHT, CANDIDATES, run

REQUIRED_KEYS = {
    "candidate_weight",
    "baseline_weight",
    "cases",
    "rank_swap_rate",
    "cases_with_order_change",
    "hit_set_changed_cases",
    "mean_recall",
    "mean_ndcg",
    "tokens",
    "budget_compliant",
    "confirmed_chunk_score_delta",
    "gate_version",
    "gate_passed",
    "report_hash",
    "support",
    "default_decision",
    "decision_reason",
}


@pytest.fixture(scope="module")
def report() -> dict[str, Any]:
    return run()


def test_report_structure_and_null_official_score(report: dict[str, Any]) -> None:
    assert report["official_score"] is None
    assert report["evaluation_type"] == "synthetic_proxy_not_official"
    assert report["baseline_weight"] == BASELINE_WEIGHT == 0.02
    assert set(report["weights"]) == {str(weight) for weight in CANDIDATES}
    for weight, row in report["weights"].items():
        assert set(row) >= REQUIRED_KEYS, weight
        assert row["cases"] == 2, weight
        assert row["baseline_weight"] == 0.02, weight
        assert row["default_decision"] == "keep_0.02", weight
        assert row["support"] == "synthetic_mechanism_only", weight
        assert row["budget_compliant"] is True, weight


def test_trust_multiplier_is_observable_and_monotone(report: dict[str, Any]) -> None:
    """确认条目的调分增量随权重单调放大, 乘子可观测."""
    deltas = [row["confirmed_chunk_score_delta"] for row in report["weights"].values()]
    assert all(delta > 0 for delta in deltas)
    assert deltas == sorted(deltas)


def test_rank_swap_rate_matches_case_counts(report: dict[str, Any]) -> None:
    """换位率与换位样本数一致, 只在合成语料上测量."""
    for weight, row in report["weights"].items():
        expected = row["cases_with_order_change"] / row["cases"]
        assert row["rank_swap_rate"] == pytest.approx(expected), weight
        assert 0.0 <= row["rank_swap_rate"] <= 1.0, weight


def test_no_default_change_without_real_corpus(report: dict[str, Any]) -> None:
    """无真实语料换位净增支撑, 默认值保持 0.02."""
    for row in report["weights"].values():
        assert row["default_decision"] == "keep_0.02"
        assert "真实语料" in row["decision_reason"]
