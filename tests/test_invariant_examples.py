"""父版和补丁的失败不得混淆，实测样本必须能追溯至同一条有效回执。"""

from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from dmsa.errors import DMSAError
from dmsa.gradient.integrated import IntegratedRSI
from dmsa.gradient.policy import RetrievalPolicy
from dmsa.mcp_server.http.app import create_app
from dmsa.memory import CodingMemory, invariant_baseline, invariant_examples, invariant_witness
from dmsa.memory.adapters.invariant_examples import parse_examples
from dmsa.memory.adapters.test_contracts import _contracts, backfill_contracts
from dmsa.memory.coding.dispatch_store import backfill_dispatch

BAD = "small.drain.output"
GOOD = "large.drain.output"
OTHER = "old.drain.order"
FLAGS = {BAD: False, GOOD: True, OTHER: True}
RAW = {
    BAD: ("items([])", "[]", "ValueError"),
    GOOD: ("items([1])", "[1]", "[1]"),
    OTHER: ("order", "ok", "ok"),
}
REV = "a" * 40
NODE = "pkg/tests/test_values.py::test_items"
RECIPE = "c" * 64


def record(mid="e" * 64):
    return invariant_baseline(mid, NODE, REV, RECIPE, [FLAGS, FLAGS])


def test_current_witness_reports_losses_even_when_failing_target_is_fixed():
    baseline = record()
    assert invariant_witness(baseline, RECIPE, FLAGS, [FLAGS, FLAGS]) == ("unresolved", BAD, GOOD)
    fixed = {**FLAGS, BAD: True}
    assert invariant_witness(baseline, RECIPE, FLAGS, [fixed, fixed]) == ("verified", "", "")
    broken = {**fixed, GOOD: False}
    assert invariant_witness(baseline, RECIPE, FLAGS, [broken, broken]) == ("regressed", GOOD, "")
    with pytest.raises(DMSAError):
        invariant_witness(baseline, RECIPE, FLAGS, [fixed, broken])


def test_examples_require_complete_stable_values_and_correct_parent_truth():
    event = record()
    receipt = invariant_examples(event, [RAW, dict(reversed(list(RAW.items())))])
    parsed = parse_examples(receipt)
    assert parsed.record == event
    assert parsed.values == (RAW[BAD], RAW[GOOD])
    assert len(parsed.lines()) == 2
    different = {**RAW, BAD: ("different", "[]", "TypeError")}
    for runs in (
        [RAW],
        [RAW, different],
        [{BAD: RAW[BAD]}] * 2,
        [{**RAW, GOOD: RAW[BAD]}] * 2,
        [{**RAW, BAD: ("a\nb", "[]", "error")}] * 2,
    ):
        with pytest.raises(DMSAError):
            invariant_examples(event, runs)
    assert parse_examples(replace(parsed, values=(RAW[GOOD], RAW[BAD])).encode()) is None


def test_sequence_quote_requires_direct_same_named_call_and_literal_expectation():
    fence = chr(96) * 3

    def rows(stmt):
        return list(
            _contracts(
                f"{fence}python path=pkg/tests/test_values.py\n"
                f"def test_items():\n    {stmt}\n{fence}"
            )
        )

    assert rows("assert list(items([1])) == [1]")[0][1] == "sequence.items"
    for stmt in (
        "assert list(other([1])) == [1]",
        "assert list(items([1])) == want",
        "if flag: assert list(items([1])) == [1]",
    ):
        assert not rows(stmt)


def test_examples_bind_to_visible_test_revision_and_abstain_on_contradictions(tmp_path):
    policy = RetrievalPolicy().changed(history_chain=2)
    memory = CodingMemory(tmp_path / "db", policy=policy.search)
    try:
        with TestClient(
            create_app(memory, "k", IntegratedRSI(memory, frozen=policy)),
            headers={"Authorization": "Bearer k"},
        ) as client:
            scope = {"repo": "p", "user_id": "u"}

            def add(key, body, role="tool", rev=REV):
                client.post(
                    "/add",
                    json={
                        **scope,
                        "request_id": key,
                        "session_id": rev,
                        "messages": [{"role": role, "content": body}],
                    },
                ).raise_for_status()

            def search(**changes):
                res = client.post("/search", json={**scope, "query": "Fix items error", **changes})
                res.raise_for_status()
                return "\n".join(h["content"].partition("[request=")[0] for h in res.json()["data"])

            fence = chr(96) * 3
            add(
                "test",
                f"{fence}python path=pkg/tests/test_values.py\ndef test_items():\n"
                "    assert list(items([1])) == [1]\n"
                f"    assert list(items([1], fallback)) == [1]\n{fence}",
            )
            mid = search().split("source_message=")[1].split()[0]
            event = record(mid)
            encoded = invariant_examples(event, [RAW, RAW])
            add("wrong-role", encoded, role="assistant")
            add("wrong-rev", encoded, rev="d" * 40)
            add("baseline", event.encode())
            assert "parent_failure_example=" not in search()
            add("example", encoded)
            assert "parent_failure_example=" in search()
            header = search()
            assert "historical_preserve=" in header
            assert "assert list(items([1], fallback)) == [1]" in header
            assert f"source_message={mid}" in header
            assert "parent_failure_example=" not in search(known_at_revision=4)
            assert "parent_failure_example=" not in search(repo="other")
            assert "parent_failure_example=" not in search(query="cost of bananas")
            assert "historical_preserve=" not in search(query="Fix items_extra")
            add(
                "similar",
                (
                    f"{fence}python path=pkg/tests/test_other.py\n"
                    "def test_items_extra():\n"
                    "    assert list(items_extra([1])) == [1]\n"
                    f"    assert list(items_extra([1], wrong)) == [9]\n{fence}"
                ),
            )
            assert "wrong" not in search()
            add("retry", encoded)
            assert "parent_control_example=" in search()
            changed = {**RAW, BAD: ("items([])", "[]", "OtherError")}
            add("disagreement", invariant_examples(event, [changed, changed]))
            assert "parent_failure_example=" not in search()
            assert "historical_preserve=" not in search()
            assert "historical_invariants=" in search()
            db = memory.store.db
            with db:
                db.execute(
                    "UPDATE memory_stats SET evicted=1 WHERE chunk_id IN "
                    "(SELECT id FROM chunks WHERE request_id='disagreement')"
                )
                db.execute("DELETE FROM code_relations WHERE rel_type GLOB 'invariant_detail:*'")
                db.execute(
                    "DELETE FROM metadata WHERE key IN (?,?)",
                    ("test_invariant_examples_v1", "test_contracts_v3"),
                )
                db.execute("DELETE FROM test_contracts WHERE family LIKE 'sequence.%'")
                db.execute("INSERT OR IGNORE INTO metadata VALUES('test_contracts_v2','1')")
            backfill_dispatch(db)
            backfill_contracts(db)
            assert "parent_failure_example=" in search()
    finally:
        memory.close()
