"""三类针对性噪声基准的结构与确定性回归测试。"""

from __future__ import annotations

from typing import Any

import pytest

from benchmarks.coding.targeted_noise import KINDS, TOP_K, run


@pytest.fixture(scope="module")
def report() -> dict[str, Any]:
    return run()


def test_report_structure_and_null_official_score(report: dict[str, Any]) -> None:
    assert report["official_score"] is None
    assert report["evaluation_type"] == "synthetic_proxy_not_official"
    assert report["support"] == "synthetic_mechanism_only"
    assert set(report["kinds"]) == set(KINDS)
    for kind, row in report["kinds"].items():
        assert row["pairs"] == 2, kind
        assert 0.0 <= row["misleading_rate"] <= 1.0, kind
        assert 0.0 <= row["gold_recall_at_k"] <= 1.0, kind


def test_misleading_rate_matches_pair_counts(report: dict[str, Any]) -> None:
    """误导率与误导配对数一致, 且覆盖三类合计口径."""
    total_pairs = 0
    total_misleading = 0
    for kind, row in report["kinds"].items():
        expected = row["misleading_pairs"] / row["pairs"]
        assert row["misleading_rate"] == round(expected, 4), kind
        total_pairs += row["pairs"]
        total_misleading += row["misleading_pairs"]
    assert report["overall"]["pairs"] == total_pairs
    assert report["overall"]["misleading_pairs"] == total_misleading
    assert report["overall"]["misleading_rate"] == round(
        total_misleading / total_pairs, 4
    )


def test_ranks_stay_within_top_k_bound(report: dict[str, Any]) -> None:
    """名次 0 表示未进 top-k, 均值不越界; gold 必须全部可召回."""
    for kind, row in report["kinds"].items():
        assert 0.0 <= row["mean_gold_rank"] <= TOP_K, kind
        assert 0.0 <= row["mean_noise_rank"] <= TOP_K, kind
        assert row["gold_recall_at_k"] == 1.0, kind


def test_worst_noise_slice_is_the_best_ranked_noise(report: dict[str, Any]) -> None:
    """最差噪声切片取各类干扰里的最好名次."""
    worst = report["worst_noise_slice"]
    assert worst is not None
    best = min(row["worst_noise"]["noise_rank"] for row in report["kinds"].values())
    assert worst["noise_rank"] == best
    assert worst["kind"] in KINDS


def test_run_is_deterministic() -> None:
    """同输入两次运行产出完全一致的报告。"""
    assert run() == run()
