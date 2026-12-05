"""检验交换比较方向的引文、来源和可见范围。"""

from fastapi.testclient import TestClient

from dmsa.gradient.integrated import IntegratedRSI
from dmsa.gradient.policy import RetrievalPolicy
from dmsa.mcp_server.http.app import create_app
from dmsa.memory import CodingMemory
from dmsa.memory.adapters.ordered_equality import ordered_query
from dmsa.memory.adapters.test_contracts import _contracts, backfill_contracts

FENCE = chr(96) * 3
SOURCE = '''def test_directions():
    """保存的对象与新对象。

    Usually old == new succeeds,
    even if new == old is false.

    See the worked example.
    """
    old, new = Stored(), Lookup()
    assert keep(old, new) is old

def test_reverse(a, b):
    assert not b == a
    assert a == b
'''
BODY = f"{FENCE}python path=tests/test_keys.py\n{SOURCE}\n{FENCE}"
QUERY = "为什么非对称相等对象的字典查找有方向？"


def test_opposite_orders_quote_complete_paragraph_and_source_lines():
    rows = list(_contracts(BODY))
    assert [r[1] for r in rows] == ["ordered.doc", "ordered.assert"]
    assert "Usually" in rows[0][3]
    assert "See the worked example" not in rows[0][3]
    for _, _, _, body in rows:
        assert len(body.splitlines()) == 2
        for row in body.splitlines():
            offset, original = row.split(" ", 1)
            assert BODY[int(offset[6:]) :].splitlines()[0].strip() == original
    assert ordered_query(QUERY)
    assert ordered_query("new == old or old == new?")
    assert not ordered_query("asymmetric time intervals")
    assert not ordered_query("are these distinct objects equal?")


def test_neither_unbound_prose_nor_an_unrelated_assert_is_evidence():
    for old, new in (
        ("new == old", "new != old"),
        ("old, new = Stored(), Lookup()", "def nested():\n        old, new = Stored(), Lookup()"),
        ("assert keep(old, new) is old", "assert works()"),
        ("    even if", "\n    even if"),
    ):
        assert "ordered.doc" not in [r[1] for r in _contracts(BODY.replace(old, new))]
    for old, new in (
        ("assert not b == a", "assert b == a"),
        ("assert not b == a", "assert b != a"),
        ("assert a == b", "a = other\n    assert a == b"),
    ):
        assert "ordered.assert" not in [r[1] for r in _contracts(BODY.replace(old, new))]


def test_http_legacy_reindex_scope_and_source_labels(tmp_path):
    policy = RetrievalPolicy().changed(history_chain=2)
    path = tmp_path / "memory.db"
    memory = CodingMemory(path, policy=policy.search)
    scope = {"user_id": "one", "repo": "project"}
    try:
        with TestClient(
            create_app(memory, "token", IntegratedRSI(memory, frozen=policy)),
            headers={"Authorization": "Bearer token"},
        ) as http:
            for index, role in enumerate(("assistant", "tool")):
                response = http.post(
                    "/add",
                    json={
                        **scope,
                        "session_id": "s",
                        "request_id": str(index),
                        "messages": [{"role": role, "content": BODY}],
                    },
                )
                response.raise_for_status()

            def note(**changes):
                response = http.post("/search", json={**scope, "query": QUERY, **changes})
                response.raise_for_status()
                return "".join(
                    row["content"].partition("[request=")[0] for row in response.json()["data"]
                )

            assert "historical_" in note()
            for change in (
                {"known_at_revision": 1},
                {"repo": "elsewhere"},
                {"user_id": "two"},
                {"query": "memory allocation"},
            ):
                assert "historical_" not in note(**change)
            unrelated = BODY.replace("test_keys.py", "test_regions.py")
            http.post(
                "/add",
                json={
                    **scope,
                    "session_id": "s",
                    "request_id": "third",
                    "messages": [{"role": "tool", "content": unrelated}],
                },
            ).raise_for_status()
            assert "historical_" not in note()
            assert "historical_" in note(known_at_revision=2)
        db = memory.store.db
        with db:
            db.execute("DELETE FROM test_contracts")
            db.execute("DELETE FROM metadata WHERE key='test_contracts_v3'")
            db.execute("INSERT OR IGNORE INTO metadata VALUES('test_contracts_v1','1')")
    finally:
        memory.close()
    reopened = CodingMemory(path)
    try:
        backfill_contracts(reopened.store.db)
        rows = reopened.store.db.execute(
            "SELECT family,count(*) FROM test_contracts GROUP BY family"
        )
        assert dict(rows) == {"ordered.assert": 2, "ordered.doc": 2}
    finally:
        reopened.close()
