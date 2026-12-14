"""写入门控拒绝分布报表的测试：归一化、空分母、未知 reason 与真实写入计数。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from benchmarks.coding.write_gate_report import (
    distribution,
    load_counters,
    registry_counters,
    replay_manifest,
)
from dmsa.errors import DMSAError
from dmsa.memory import CodingMemory, SourceMessage
from dmsa.memory.coding.admission import COUNTER_PREFIX, REASON_REDUNDANT
from dmsa.observability.metrics import get_registry


@pytest.fixture(autouse=True)
def _fresh_registry():
    registry = get_registry()
    registry.reset()
    yield registry
    registry.reset()


def test_distribution_normalizes_known_reasons() -> None:
    counters = {
        f"{COUNTER_PREFIX}novel": 3,
        f"{COUNTER_PREFIX}redundant": 1,
        f"{COUNTER_PREFIX}empty_content": 1,
    }
    report = distribution(counters)
    assert report["n_decisions"] == 5
    assert report["n_rejected"] == 2
    assert report["rejection_rate"] == pytest.approx(0.4)
    assert report["reason_rates"]["novel"] == pytest.approx(0.6)
    assert report["reasons"]["idempotent"] == 0.0
    assert report["official_score"] is None


def test_distribution_empty_denominator_returns_none() -> None:
    report = distribution({})
    assert report["n_decisions"] == 0
    assert report["rejection_rate"] is None
    assert set(report["reason_rates"].values()) == {None}


def test_distribution_isolates_unknown_reasons() -> None:
    report = distribution({f"{COUNTER_PREFIX}novel": 1, f"{COUNTER_PREFIX}mystery": 2})
    assert report["unknown_reasons"] == {f"{COUNTER_PREFIX}mystery": 2}
    assert report["n_decisions"] == 3
    assert report["reason_rates"]["novel"] == pytest.approx(1 / 3)


def test_load_counters_accepts_both_export_shapes(tmp_path) -> None:
    flat = tmp_path / "flat.json"
    flat.write_text(json.dumps({f"{COUNTER_PREFIX}novel": 2}), encoding="utf8")
    assert load_counters(flat) == {f"{COUNTER_PREFIX}novel": 2.0}

    exported = tmp_path / "export.json"
    exported.write_text(
        json.dumps({"counters": [{"name": f"{COUNTER_PREFIX}novel", "value": 4}]}),
        encoding="utf8",
    )
    assert load_counters(exported) == {f"{COUNTER_PREFIX}novel": 4.0}


def test_load_counters_rejects_bad_input(tmp_path) -> None:
    broken = tmp_path / "broken.json"
    broken.write_text("{not json", encoding="utf8")
    with pytest.raises(DMSAError, match="cannot read"):
        load_counters(broken)
    odd = tmp_path / "odd.json"
    odd.write_text("[1, 2]", encoding="utf8")
    with pytest.raises(DMSAError, match="unexpected shape"):
        load_counters(odd)


def test_real_writes_feed_the_counters(tmp_path) -> None:
    mem = CodingMemory(tmp_path / "db")
    first = [SourceMessage("user", "hello world plain text")]
    mem.add("r1", "u", "s1", first)
    mem.add("r2", "u", "s2", [SourceMessage("user", "hello world plain text")])
    counters = registry_counters()
    assert counters[f"{COUNTER_PREFIX}novel"] == 1.0
    assert counters[f"{COUNTER_PREFIX}{REASON_REDUNDANT}"] == 1.0
    report = distribution(counters)
    assert report["n_rejected"] == 1
    assert report["reasons"]["idempotent"] == 0.0


def test_replay_manifest_reports_frozen_fixture_shape(tmp_path) -> None:
    manifest = Path(__file__).resolve().parents[1] / "benchmarks/coding/fixtures/mini.json"
    report = replay_manifest(manifest, tmp_path)
    assert report["n_evidence_writes"] + report["n_noise_writes"] == report["n_decisions"]
    assert report["official_score"] is None
    assert report["rejection_rate"] is not None
