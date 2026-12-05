"""行为回执经普通 Add/Search 投递，引用、对照、角色和版本范围可核查。"""

from fastapi.testclient import TestClient

from benchmarks.coding.chain_http import _http
from dmsa.gradient.integrated import IntegratedRSI
from dmsa.gradient.policy import RetrievalPolicy
from dmsa.mcp_server.http.app import create_app
from dmsa.memory import CodingMemory
from dmsa.memory.kernel.behavior_replay import behavior_note

RECORD = "\n".join(
    (
        "[behavior-replay v1]",
        "subject=sender identity",
        "action=Signal.connect+Signal.send",
        "test=tests/test_core.py::test_int",
        "probe=" + "c" * 64,
        "reference=" + "a" * 40,
        "current=" + "b" * 40,
        "int.equal_distinct callbacks 1 0",
        "object.same callbacks 1 1",
    )
)
QUERY = "restore identity for int senders"


def row(body, cid="a", role="tool"):
    return (cid * 64, 1.0, {"text": body, "role": role})


def test_http_returns_one_reference_and_both_sides(tmp_path):
    turn = {
        "request_id": "one",
        "session_id": "s",
        "messages": [{"role": "tool", "content": RECORD}],
    }
    raw, _, _ = _http([turn], {"repo": "p", "query": QUERY}, 2, tmp_path)
    head = raw.partition("[request=")[0]
    assert (
        "behavior=Signal.connect+Signal.send reference=aaaaaaaaaaaa current=bbbbbbbbbbbb @" in head
    )
    assert "int equal_distinct callbacks: reference=1, current=0" in head
    assert "object same callbacks: reference=1, current=1" in head


def test_malformed_missing_controls_and_contradiction_get_no_note():
    for body in (
        RECORD.replace("current=" + "b" * 40, "current=" + "a" * 40),
        RECORD.replace("tests/test_core.py", "tests/../core.py"),
        RECORD + "\nint.equal_distinct callbacks 0 1",
        RECORD.replace("callbacks 1 1", "callbacks 1 0"),
        RECORD.replace("object.same callbacks", "object.same unrelated_metric"),
        RECORD.replace("callbacks 1 0", "callbacks zero 0"),
    ):
        assert not behavior_note([row(body)], QUERY)
    assert not behavior_note([row(RECORD, role="assistant")], QUERY)
    assert not behavior_note([row(RECORD)], "disconnect a signal")
    assert "behavior_conflict=" in behavior_note(
        [row(RECORD), row(RECORD.replace("callbacks 1 0", "callbacks 2 0"), "b")], QUERY
    )


def test_corroborating_tests_and_symptom_query_keep_a_cited_observation(tmp_path):
    other = RECORD.replace("test_core.py", "test_sender.py")
    turns = [
        {"request_id": str(i), "session_id": "s", "messages": [{"role": "tool", "content": body}]}
        for i, body in enumerate([RECORD, other])
    ]
    raw, _, _ = _http(
        turns, {"repo": "p", "query": "an equal int sender fails to notify a receiver"}, 2, tmp_path
    )
    head = raw.partition("[request=")[0]
    assert "behavior=" in head
    assert "corroborating_test=" in head
    assert "tests/test_sender.py::test_int" in head
    assert "tests/test_core.py::test_int" in head
    for q in (
        "unequal int sender fails to notify a receiver",
        "equal float sender fails to notify",
    ):
        assert not behavior_note([row(RECORD)], q)


def test_small_http_budget_preserves_complete_core_and_actual_source(tmp_path):
    policy = RetrievalPolicy().changed(history_chain=2, max_tokens=85)
    mem = CodingMemory(tmp_path / "m.db", policy=policy.search)
    try:
        with TestClient(
            create_app(mem, "k", IntegratedRSI(mem, frozen=policy)),
            headers={"Authorization": "Bearer k"},
        ) as http:
            scope = {"user_id": "u", "repo": "p"}
            http.post(
                "/add",
                json={
                    **scope,
                    "session_id": "s",
                    "request_id": "one",
                    "messages": [{"role": "tool", "content": RECORD}],
                },
            ).raise_for_status()
            result = http.post("/search", json={**scope, "top_k": 1, "query": QUERY})
            result.raise_for_status()
            hit = result.json()["data"][0]
            assert "@" + hit["id"] in hit["content"]
            assert "test=tests/test_core.py::test_int" in hit["content"]
            assert "callbacks: reference=1, current=0" in hit["content"]
            assert "callbacks: reference=1, current=1" in hit["content"]
    finally:
        mem.close()


def test_compatible_superset_keeps_its_own_citation():
    more = RECORD.replace(
        "\nint.equal_distinct", "\nhelpers=old.py::old_key new.py::key\nint.equal_distinct"
    )
    more += "\nint.equal_distinct helper.return value address"
    note = behavior_note([row(RECORD), row(more, "b")], QUERY)
    assert "@" + ("b" * 64) in note
    assert "reference helper=old_key, current helper=key" in note
    assert "helper.return: reference=value, current=address" in note


def test_partial_tool_receipt_cannot_hide_a_conflicting_tail(tmp_path):
    prefix = RECORD + "\nint." + "x" * 760 + " callbacks 1 1"
    assert behavior_note([row(prefix)], QUERY)
    turn = {
        "request_id": "partial",
        "session_id": "s",
        "messages": [
            {
                "role": "tool",
                "content": prefix + "\n" + "x" * 2500 + "\nint.equal_distinct callbacks 0 1",
            }
        ],
    }
    raw, _, _ = _http([turn], {"repo": "p", "query": QUERY}, 2, tmp_path)
    assert "[behavior-replay v1]" in raw
    assert "behavior=" not in raw.partition("[request=")[0]


def test_asof_and_scope_cannot_inherit_a_later_witness(tmp_path):
    policy = RetrievalPolicy().changed(history_chain=2)
    mem = CodingMemory(tmp_path / "m.db", policy=policy.search)
    try:
        with TestClient(
            create_app(mem, "k", IntegratedRSI(mem, frozen=policy)),
            headers={"Authorization": "Bearer k"},
        ) as http:
            scope = {"user_id": "u", "repo": "p"}
            for i, text in enumerate(("sender identity known", RECORD)):
                http.post(
                    "/add",
                    json={
                        **scope,
                        "session_id": "s",
                        "request_id": str(i),
                        "messages": [{"role": "tool", "content": text}],
                    },
                ).raise_for_status()
            for override in ({"known_at_revision": 1}, {"repo": "q"}, {"user_id": "other"}):
                resp = http.post("/search", json={**scope, **override, "query": QUERY, "top_k": 3})
                resp.raise_for_status()
                assert all(
                    "behavior=" not in r["content"].partition("[request=")[0]
                    for r in resp.json()["data"]
                )
    finally:
        mem.close()
