"""观测层同键撤销与 re-promote: 双向归位、并列保留、时间旅行与显式通道。"""

import pytest

from dmsa.memory import AsOf, CodingMemory, SearchPolicy, SourceMessage
from dmsa.memory.coding.models import CodingMemoryValidationError
from dmsa.memory.kernel.observation_lifecycle import (
    STATE_ACTIVE,
    STATE_REVOKED,
    cond_key,
    observation_history,
    repromote_observation,
    revoke_observation,
)
from dmsa.memory.kernel.observations import condition_notes, parse_observations

PASS_LINE = "metric=price cache=off expected=100 actual=100"
FAIL_LINE = "metric=price cache=on expected=100 actual=120"
FIX_LINE = "metric=price cache=on expected=100 actual=100"


def notes(mem):
    seeds = {r["id"]: 1.0 for r in mem.store.rows("u")}
    return condition_notes(mem.store, "u", seeds, None, 1.0)


def key_of(line):
    obs = parse_observations(line)[0]
    return obs.metric, cond_key(obs.conditions)


def test_supersede_revokes_conflicting_older_observation(tmp_path):
    mem = CodingMemory(tmp_path / "db", policy=SearchPolicy(observation_weight=1))
    mem.add("1", "u", "s", [SourceMessage("tool", PASS_LINE), SourceMessage("tool", FAIL_LINE)])
    assert notes(mem)
    mem.add("2", "u", "s", [SourceMessage("tool", FIX_LINE)])
    assert not notes(mem)
    metric, key = key_of(FAIL_LINE)
    history = observation_history(mem.store.db, "u", "s", metric, key)
    states = {row["quote"]: row["state"] for row in history}
    assert states[FAIL_LINE] == STATE_REVOKED
    assert states[FIX_LINE] == STATE_ACTIVE
    mem.close()


def test_bidirectional_reconcile_survives_out_of_order_insert(tmp_path):
    mem = CodingMemory(tmp_path / "db", policy=SearchPolicy(observation_weight=1))
    mem.add("1", "u", "s", [SourceMessage("tool", PASS_LINE), SourceMessage("tool", FAIL_LINE)])
    metric, key = key_of(FIX_LINE)
    newer = parse_observations(FIX_LINE)[0]
    older = parse_observations(FAIL_LINE)[0]
    mem.store.db.execute("DELETE FROM observation_status")
    from dmsa.memory.kernel.observation_lifecycle import record_observation

    record_observation(mem.store.db, "u", "s", "early-newer", 9, newer)
    record_observation(mem.store.db, "u", "s", "late-older", 3, older)
    history = observation_history(mem.store.db, "u", "s", metric, key)
    states = {row["mid"]: row["state"] for row in history}
    assert states["late-older"] == STATE_REVOKED
    assert states["early-newer"] == STATE_ACTIVE
    mem.close()


def test_same_revision_conflict_keeps_both(tmp_path):
    mem = CodingMemory(tmp_path / "db", policy=SearchPolicy(observation_weight=1))
    mem.add("1", "u", "s", [SourceMessage("tool", FAIL_LINE), SourceMessage("tool", FIX_LINE)])
    metric, key = key_of(FAIL_LINE)
    history = observation_history(mem.store.db, "u", "s", metric, key)
    assert {row["state"] for row in history} == {STATE_ACTIVE}
    assert not notes(mem)
    mem.close()


def test_explicit_revoke_and_repromote(tmp_path):
    mem = CodingMemory(tmp_path / "db", policy=SearchPolicy(observation_weight=1))
    mem.add("1", "u", "s", [SourceMessage("tool", PASS_LINE), SourceMessage("tool", FAIL_LINE)])
    assert notes(mem)
    metric, key = key_of(FAIL_LINE)
    row = next(
        r
        for r in observation_history(mem.store.db, "u", "s", metric, key)
        if r["quote"] == FAIL_LINE
    )
    revoke_observation(
        mem.store.db,
        "u",
        "s",
        row["mid"],
        row["quote"],
        metric,
        key,
        decided_by="manual",
        revision=5,
    )
    assert not notes(mem)
    repromote_observation(
        mem.store.db,
        "u",
        "s",
        row["mid"],
        row["quote"],
        metric,
        key,
        decided_by="manual",
        revision=6,
    )
    assert notes(mem)
    mem.close()


def test_revocation_only_applies_after_decision_revision(tmp_path):
    mem = CodingMemory(tmp_path / "db", policy=SearchPolicy(observation_weight=1))
    mem.add("1", "u", "s", [SourceMessage("tool", PASS_LINE), SourceMessage("tool", FAIL_LINE)])
    metric, key = key_of(FAIL_LINE)
    row = next(
        r
        for r in observation_history(mem.store.db, "u", "s", metric, key)
        if r["quote"] == FAIL_LINE
    )
    revoke_observation(
        mem.store.db,
        "u",
        "s",
        row["mid"],
        row["quote"],
        metric,
        key,
        decided_by="manual",
        revision=5,
    )
    seeds = {r["id"]: 1.0 for r in mem.store.rows("u")}
    as_of_early = condition_notes(mem.store, "u", seeds, AsOf(revision=1), 1.0)
    assert as_of_early
    assert not notes(mem)
    mem.close()


def test_unknown_observation_raises(tmp_path):
    mem = CodingMemory(tmp_path / "db")
    for action in (revoke_observation, repromote_observation):
        with pytest.raises(CodingMemoryValidationError):
            action(
                mem.store.db,
                "u",
                "s",
                "nope",
                "quote",
                "price",
                "cache=off",
                decided_by="manual",
                revision=1,
            )
    mem.close()
