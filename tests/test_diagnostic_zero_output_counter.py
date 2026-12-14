"""「触发但零产出」常驻计数器的回归门禁。"""

from dataclasses import replace

import pytest

from dmsa.memory import CodingMemory, SearchPolicy, SourceMessage
from dmsa.memory.kernel.selector import (
    NOTES,
    TRIGGERED,
    ZERO_OUTPUT,
    discriminate,
)
from dmsa.observability.metrics import get_registry


@pytest.fixture(autouse=True)
def _fresh_registry():
    registry = get_registry()
    registry.reset()
    yield registry
    registry.reset()


def _add_session(mem, key, failure, fix, check, extra_failure=None):
    msgs = [SourceMessage("user", "stale cache"), SourceMessage("tool", failure)]
    if extra_failure:
        msgs.insert(1, SourceMessage("tool", extra_failure))
    msgs.append(
        SourceMessage("assistant", f"```python path=cache.py\ndef key():\n    {fix}\n```")
    )
    msgs.append(SourceMessage("tool", f"tests/test_cache.py::{check} PASSED"))
    mem.add(key, "u", key, msgs)


def _seeds(mem):
    return {r["id"]: 0.1 for r in mem.store.rows("u") if r["role"] == "episode"}


def _contrast_memory(tmp_path):
    policy = SearchPolicy(neighbor_window=0)
    mem = CodingMemory(tmp_path / "db", policy=policy)
    _add_session(mem, "0", "tests/test_cache.py::test_tenant FAILED", "return tenant, item",
                 "test_tenant")
    _add_session(
        mem,
        "1",
        "tests/test_cache.py::test_clock FAILED",
        "return now + ttl",
        "test_clock",
        extra_failure="tests/test_cache.py::test_tenant PASSED",
    )
    _add_session(mem, "3", "tests/test_cache.py::test_tenant FAILED", "return normalized_id",
                 "test_other")
    return mem, policy


def test_trigger_without_contrast_counts_zero_output(tmp_path):
    policy = SearchPolicy(neighbor_window=0)
    mem = CodingMemory(tmp_path / "db", policy=policy)
    _add_session(mem, "0", "tests/test_cache.py::test_tenant FAILED", "return tenant", "test_a")
    notes = discriminate(mem.store, "u", "stale cache bug", _seeds(mem),
                         replace(policy, diagnostic_weight=1), None)
    registry = get_registry()
    assert notes == {}
    assert registry.counter(TRIGGERED).value == 1
    assert registry.counter(ZERO_OUTPUT).value == 1
    assert registry.counter(NOTES).value == 0


def test_contrast_produces_note_and_counts_notes(tmp_path):
    mem, policy = _contrast_memory(tmp_path)
    notes = discriminate(mem.store, "u", "stale cache bug", _seeds(mem),
                         replace(policy, diagnostic_weight=1), None)
    registry = get_registry()
    assert notes
    assert registry.counter(TRIGGERED).value == 1
    assert registry.counter(ZERO_OUTPUT).value == 0
    assert registry.counter(NOTES).value == len(notes)


@pytest.mark.parametrize(
    ("query", "weight", "use_ranks"),
    [("cache feature", 1, True), ("stale cache bug", 0, True), ("stale cache bug", 1, False)],
)
def test_not_triggered_does_not_touch_counters(tmp_path, query, weight, use_ranks):
    policy = SearchPolicy(neighbor_window=0)
    mem = CodingMemory(tmp_path / "db", policy=policy)
    _add_session(mem, "0", "tests/test_cache.py::test_tenant FAILED", "return tenant", "test_a")
    ranks = _seeds(mem) if use_ranks else {}
    discriminate(mem.store, "u", query, ranks, replace(policy, diagnostic_weight=weight), None)
    registry = get_registry()
    assert registry.counter(TRIGGERED).value == 0
    assert registry.counter(ZERO_OUTPUT).value == 0


def test_registry_exports_counters_and_keeps_invariant(tmp_path):
    mem, policy = _contrast_memory(tmp_path)
    for query in ("stale cache bug", "cache feature", "another stale bug"):
        discriminate(mem.store, "u", query, _seeds(mem), replace(policy, diagnostic_weight=1),
                     None)
    exported = {item["name"]: item["value"] for item in get_registry().export()["counters"]}
    assert {TRIGGERED, ZERO_OUTPUT, NOTES} <= set(exported)
    assert exported[ZERO_OUTPUT] <= exported[TRIGGERED]
    assert exported[TRIGGERED] == 2
