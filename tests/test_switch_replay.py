"""七开关配对回放基准的结构与判别力回归测试。"""

from __future__ import annotations

from typing import Any

import pytest

from benchmarks.coding.switch_replay import VALUES, measure, run

REQUIRED_KEYS = {
    "value",
    "cases",
    "mean_recall",
    "mean_ndcg",
    "tokens",
    "budget_compliant",
    "hit_sets_changed",
    "gate_version",
    "gate_passed",
    "report_hash",
    "mechanism",
    "support",
    "default_decision",
    "decision_reason",
}


@pytest.fixture(scope="module")
def report() -> dict[str, Any]:
    return run()


def test_report_structure_and_null_official_score(report: dict) -> None:
    assert report["official_score"] is None
    assert report["evaluation_type"] == "synthetic_proxy_not_official"
    assert set(report["switches"]) == set(VALUES)
    for name, row in report["switches"].items():
        assert set(row) >= REQUIRED_KEYS, name
        assert row["cases"] == 2, name
        assert row["default_decision"] == "keep_manual", name
        assert row["support"] == "synthetic_mechanism_only", name


def test_relation_window_expands_relation_neighbors() -> None:
    row = measure("relation_window")
    assert row["mean_recall"] == {"default": 0.0, "enabled": 1.0}
    assert row["hit_sets_changed"] is True
    assert all(m["shared_relation_target_chunks"] == 2 for m in row["mechanism"])


def test_observation_and_slot_packing_show_net_gain(report: dict) -> None:
    observation = report["switches"]["observation_weight"]
    assert observation["mean_recall"]["enabled"] > observation["mean_recall"]["default"]
    assert all(m["observation_notes_attached"] for m in observation["mechanism"])
    slot = report["switches"]["slot_packing"]
    assert slot["mean_recall"]["enabled"] > slot["mean_recall"]["default"]
    assert all(m["hit_order_changed"] for m in slot["mechanism"])
    assert all(m["slots"] for m in slot["mechanism"])
    assert slot["budget_compliant"] is True


def test_verification_weight_has_no_fabricated_gain() -> None:
    row = measure("verification_weight")
    assert row["mean_recall"]["default"] == row["mean_recall"]["enabled"]
    assert row["hit_sets_changed"] is False
    assert all(m["patch_chunk_score_delta"] > 0 for m in row["mechanism"])
    assert row["gate_passed"] is False


def test_lineage_transparency_measured(report: dict[str, Any]) -> None:
    row = report["switches"]["lineage_window"]
    assert row["supersession_delivery"] == {"default": 0.0, "enabled": 1.0}
    assert row["provenance_accuracy"] == {"default": 1.0, "enabled": 1.0}
    assert row["gate_passed"] is True
