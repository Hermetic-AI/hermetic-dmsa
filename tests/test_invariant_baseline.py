"""逐项验证基线、负对照、时序与冲突回执。"""

from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from dmsa.errors import DMSAError
from dmsa.gradient.integrated import IntegratedRSI
from dmsa.gradient.policy import RetrievalPolicy
from dmsa.mcp_server.http.app import create_app
from dmsa.memory import CodingMemory, invariant_baseline, invariant_delta
from dmsa.memory.adapters.invariant import PREFIX, parse_baseline
from dmsa.memory.coding.dispatch_store import backfill_dispatch

REV = "a" * 40
SOURCE = "b" * 64
NODE = "tests/test_maps.py::test_direction"
RECIPE = "c" * 64
A, B, C = "inverse.a.undo.order", "inverse.b.undo.order", "forward.b.undo.order"
PARENT = {A: False, B: True, C: False}


def make(runs=(PARENT, PARENT), source=SOURCE):
    return invariant_baseline(source, NODE, REV, RECIPE, runs)


def test_parent_baseline_and_named_control_are_reproducible():
    record = make()
    assert parse_baseline(record.encode()) == record
    assert record == make([dict(reversed(list(PARENT.items()))), PARENT])
    assert record.failing == C
    assert record.control == B
    assert invariant_delta(record, RECIPE, PARENT, [PARENT, PARENT]) == ((), ())
    changed = {A: True, B: False, C: True}
    assert invariant_delta(record, RECIPE, PARENT, [changed, changed]) == ((B,), (C, A))
    all_green = {B: True}
    record = make([all_green, all_green])
    assert not record.failing
    assert not record.control


@pytest.mark.parametrize(
    "runs",
    [
        [],
        [PARENT],
        [{}, {}],
        [{B: False}] * 2,
        [PARENT, {B: True}],
        [PARENT, {**PARENT, A: True}],
        [{B: 1}] * 2,
        [{"a\nb": True}] * 2,
    ],
)
def test_incomplete_or_inconsistent_baseline_abstains(runs):
    with pytest.raises(DMSAError):
        make(runs)


def test_delta_requires_same_recipe_complete_check_set_and_correct_baseline():
    record = make()
    bad = {A: False, B: True}
    for rec, recipe, base, runs in [
        (record, "d" * 64, PARENT, [PARENT] * 2),
        (record, RECIPE, bad, [bad] * 2),
        (record, RECIPE, PARENT, [bad] * 2),
        (record, RECIPE, PARENT, [bad, PARENT]),
        (replace(record, passed=2), RECIPE, PARENT, [PARENT] * 2),
        (replace(record, failing=B, control=A), RECIPE, PARENT, [PARENT] * 2),
    ]:
        with pytest.raises(DMSAError):
            invariant_delta(rec, recipe, base, runs)
    assert not parse_baseline(replace(record, node="../" + NODE).encode())
    assert not parse_baseline(replace(record, control="wrong.metric").encode())
    assert not parse_baseline(PREFIX + '{"source":null}')


def test_search_links_only_matching_visible_stable_tool_receipts(tmp_path):
    policy = RetrievalPolicy().changed(history_chain=2)
    memory = CodingMemory(tmp_path / "memory.db", policy=policy.search)
    scope = {"user_id": "u", "repo": "p"}
    try:
        with TestClient(
            create_app(memory, "k", IntegratedRSI(memory, frozen=policy)),
            headers={"Authorization": "Bearer k"},
        ) as http:

            def add(key, body, role="tool", rev=REV):
                http.post(
                    "/add",
                    json={
                        **scope,
                        "request_id": key,
                        "session_id": rev,
                        "messages": [{"role": role, "content": body}],
                    },
                ).raise_for_status()

            def search(**kwargs):
                res = http.post(
                    "/search",
                    json={
                        **scope,
                        "query": "why do asymmetric equality comparisons differ?",
                        **kwargs,
                    },
                )
                res.raise_for_status()
                return "".join(r["content"].partition("[request=")[0] for r in res.json()["data"])

            fence = chr(96) * 3
            add(
                "test",
                f"{fence}python path=tests/test_maps.py\ndef test_direction(a,b):\n"
                f"    assert a == b\n    assert not b == a\n{fence}",
            )
            mid = search().split("source_message=")[1].split()[0]
            record = make(source=mid)
            add("bad_role", record.encode(), "assistant")
            add("bad_source", replace(record, source="d" * 64).encode())
            add("bad_session", record.encode(), rev="e" * 40)
            add("bad_node", replace(record, node=NODE + "s").encode())
            assert "historical_invariants=" not in search()
            add("observed", record.encode())
            add("retry", record.encode())
            header = search()
            assert "historical_invariants=1/3" in header
            assert f"parent_failed_check={C}" in header
            assert f"parent_passed_control={B}" in header
            for opts in (
                {"known_at_revision": 5},
                {"user_id": "other"},
                {"repo": "other"},
                {"query": "render menu colors"},
            ):
                assert "historical_invariants=" not in search(**opts)
            add("conflict", make([{A: True, B: True, C: False}] * 2, mid).encode())
            assert "historical_invariants=" not in search()
            db = memory.store.db
            with db:
                db.execute(
                    "UPDATE memory_stats SET evicted=1 WHERE chunk_id IN "
                    "(SELECT id FROM chunks WHERE request_id='conflict')"
                )
                db.execute("DELETE FROM code_relations WHERE rel_type GLOB 'invariant_for:*'")
                db.execute("DELETE FROM metadata WHERE key='test_invariant_v1'")
            backfill_dispatch(db)
            assert "historical_invariants=1/3" in search()
    finally:
        memory.close()
