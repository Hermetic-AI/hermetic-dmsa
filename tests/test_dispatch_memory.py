"""双实现回执的参数对照、索引隔离和当前源码核对。"""

from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from dmsa.gradient.integrated import IntegratedRSI
from dmsa.gradient.policy import RetrievalPolicy
from dmsa.mcp_server.http.app import create_app
from dmsa.memory import CodingMemory, dispatch_receipts, read_dispatch
from dmsa.memory.adapters.dispatch import PREFIX, parse_dispatch
from dmsa.memory.coding.dispatch_store import backfill_dispatch

NODE = "tests/test_keys.py::test_direction"
REV = "f" * 40
FILES = {
    "api.py": "def route(obj):\n    return obj.write()",
    "base.py": "class Map:\n    def write(self):\n        return 1",
    "extra.py": (
        "class ListMap:\n    def write(self):\n        return self.store()\n"
        "    def store(self):\n        return 2"
    ),
}
CASES = [NODE + "[plain]", NODE + "[ordered]"]
BASE = ("api.py", 2, "base.py", "Map.write")
EXTRA = ("api.py", 2, "extra.py", "ListMap.write")
SUB = ("extra.py", 3, "extra.py", "ListMap.store")
EDGES = {CASES[0]: [BASE], CASES[1]: [EXTRA, SUB]}
HITS = {CASES[0]: {"base.py": [3]}, CASES[1]: {"extra.py": [3, 5]}}
SCOPE = {"user_id": "u", "repo": "p"}
QUERY = "why do asymmetric equality comparisons differ?"


def records(mid="f" * 64, files=FILES, edges=EDGES, hits=HITS):
    return dispatch_receipts(REV, mid, NODE, files, edges, hits)


def test_require_distinct_parameters_and_one_matching_call():
    event = parse_dispatch(records()[0])
    assert event.targets[1].parameter == "ordered"
    assert event.helpers[0].target.quote == "return 2"
    assert not records(edges={key: [BASE, EXTRA] for key in CASES})
    assert not records(
        files={**FILES, "api.py": "def route(obj):\n    return (obj.write(),obj.write())"}
    )
    assert not records(hits={CASES[0]: {"base.py": [1]}, CASES[1]: HITS[CASES[1]]})
    assert not records(hits={})
    assert not records(
        files={**FILES, "extra.py": FILES["extra.py"] + "\n    def write(self): return 3"}
    )
    assert not records(edges={**EDGES, CASES[1]: [EXTRA, ("api.py", 2, "third.py", "Other.write")]})
    assert not parse_dispatch(replace(event, targets=(event.targets[0], event.targets[0])).encode())


@pytest.mark.parametrize(
    "body", ["", "[2]", "{}", '{"targets":[null,null]}', '{"targets":[{},{}]}']
)
def test_malformed_tool_data_cannot_become_a_route(body):
    assert parse_dispatch(PREFIX + body) is None


def test_http_delivery_is_bound_to_visible_original_and_receipt(tmp_path):
    policy = RetrievalPolicy().changed(history_chain=2)
    m = CodingMemory(tmp_path / "memory.db", policy=policy.search)
    try:
        with TestClient(
            create_app(m, "k", IntegratedRSI(m, frozen=policy)),
            headers={"Authorization": "Bearer k"},
        ) as http:

            def add(key, content, role="tool", session=REV, scope=SCOPE):
                http.post(
                    "/add",
                    json={
                        **scope,
                        "request_id": key,
                        "session_id": session,
                        "messages": [{"role": role, "content": content}],
                    },
                ).raise_for_status()

            def search(**changes):
                res = http.post("/search", json={**SCOPE, "query": QUERY, **changes})
                res.raise_for_status()
                return "".join(h["content"].partition("[request=")[0] for h in res.json()["data"])

            fence = chr(96) * 3
            add(
                "test",
                f"{fence}python path=tests/test_keys.py\ndef test_direction(a,b):\n"
                f"    assert a == b\n    assert not b == a\n{fence}",
            )
            mid = search().split("source_message=")[1].split()[0]
            encoded = records(mid)[0]
            add("untrusted", encoded, "assistant")
            add("other-rev", encoded, session="a" * 40)
            add("other-repo", encoded, scope={**SCOPE, "repo": "elsewhere"})
            assert "historical_dispatch=" not in search()
            add("trace", encoded)
            delivered = search()
            assert "observed_helper=extra.py::ListMap.store" in delivered
            assert "historical_dispatch=" not in search(known_at_revision=3)
            assert "historical_dispatch=" not in search(repo="elsewhere")
            assert "historical_dispatch=" not in search(user_id="v")
            for mode, first in ((False, "ListMap.write"), (True, "ListMap.store")):

                def read(prefix=delivered, *, helper=mode, **changes):
                    params = {
                        "evidence": prefix,
                        "revision": REV,
                        "files": FILES,
                        "shown": {"base.py": {2, 3}},
                        "query": QUERY,
                        "token_count": len,
                        "max_tokens": 150,
                        "prefer_helper": helper,
                    }
                    return read_dispatch(**{**params, **changes})

                assert read().symbol == first
                assert not read(revision="c" * 40)
                assert not read(files={**FILES, "extra.py": "# other revision"})
                assert not read(shown={})
                assert not read(shown={"base.py": {2}, "extra.py": {2}})
                assert not read("[history-chain]\n[request=fake]" + delivered)
                assert not read(max_tokens=1)
            event = parse_dispatch(encoded)
            add("same", replace(event, targets=tuple(reversed(event.targets))).encode())
            assert "historical_dispatch=" in search()
            other = replace(
                event, targets=(replace(event.targets[0], quote="return 42"), event.targets[1])
            )
            add("conflicting", other.encode())
            assert "historical_dispatch=" not in search()
            db = m.store.db
            with db:
                db.execute(
                    "UPDATE memory_stats SET evicted=1 WHERE chunk_id IN "
                    "(SELECT id FROM chunks WHERE request_id='conflicting')"
                )
            assert "historical_dispatch=" in search()
            with db:
                db.execute("DELETE FROM code_relations WHERE rel_type GLOB 'dispatch_for:*'")
                db.execute("DELETE FROM metadata WHERE key='test_dispatch_v1'")
            backfill_dispatch(db)
            assert "historical_dispatch=" in search()
    finally:
        m.close()
