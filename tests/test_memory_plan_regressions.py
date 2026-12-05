"""比赛入口的错误归因、空占位及重复配对回归。"""

from fastapi.testclient import TestClient

from benchmarks.coding.effectiveness import paired_comparison
from dmsa.mcp_server.http.app import create_app
from dmsa.memory import CodingMemory, SearchPolicy
from dmsa.memory.coding.episode_store import REL_DERIVED_FROM


def submit(client, key, content, role="assistant", session="s"):
    return client.post(
        "/add",
        headers={"X-Api-Key": "test"},
        json={
            "user_id": "u",
            "request_id": key,
            "session_id": session,
            "messages": [{"role": role, "content": content}],
        },
    )


def test_evidence_across_requests(tmp_path):
    memory = CodingMemory(tmp_path / "state")
    client = TestClient(create_app(memory, "test"))
    messages = [
        ("user", "src/cache.py returns stale prices"),
        ("assistant", "Maybe because TTL expired in src/cache.py"),
        ("assistant", "Root cause: cache key misses tenant"),
        (
            "assistant",
            "diff --git a/src/cache.py b/src/cache.py\n--- a/src/cache.py\n"
            "+++ b/src/cache.py\n@@ -1 +1 @@\n-key = id\n+key = (tenant, id)",
        ),
        ("tool", "pytest tests/test_theme.py::test_color PASSED"),
    ]
    for i, (role, content) in enumerate(messages):
        assert submit(client, str(i), content, role).status_code == 200
    assert not any(r["role"] == "episode" for r in memory.store.rows("u"))
    assert submit(client, "5", "tests/test_cache.py::test_tenant PASSED", "tool").status_code == 200
    rows = memory.store.rows("u")
    card = next(r for r in rows if r["role"] == "episode")
    assert "misses tenant" in card["text"]
    assert "TTL" not in card["text"]
    sources = memory.store.lineage_targets("u", (card["id"],), REL_DERIVED_FROM)[card["id"]]
    assert {r["request_id"] for r in rows if r["id"] in sources} == {"0", "2", "3", "5"}
    assert all(r["outcome"] == "unknown" for r in rows if r["request_id"] in {"0", "1"})
    memory.close()


def test_stale_continuation_does_not_consume_top_one(tmp_path):
    memory = CodingMemory(tmp_path / "state", policy=SearchPolicy(chunk_size=200, chunk_overlap=0))
    client = TestClient(create_app(memory, "test"))
    submit(client, "old", "[tool_use Write] " + "legacy_data " * 80)
    submit(client, "new", "legacy_data CacheKey regression", session="other")
    rows = memory.store.rows("u")
    stale = next(r["id"] for r in rows if r["request_id"] == "old" and r["start"] > 0)
    valid = next(r["id"] for r in rows if r["request_id"] == "new")
    hits = memory.retriever.pack_hits(
        "u", 1, SearchPolicy(neighbor_window=0), {stale: 2, valid: 1}, None
    )
    assert [h.id for h in hits] == [valid]
    memory.close()


def test_each_noise_level_contributes_one_pair():
    levels = {}
    for level in ("low", "high"):
        levels[level] = [
            {
                "task_id": "one",
                "arm": arm,
                "evidence_recall": 0,
                "agent_result": {"resolved": level == "low" and arm == "on", "test_passed": True},
            }
            for arm in ("on", "off")
        ]
    report = paired_comparison({"noise_levels": levels}, arm_on="on", arm_off="off")
    assert report["paired_tasks"] == 2
    assert report["resolved_rescues"] == 1


def test_missing_verdict_cannot_become_a_rescue():
    rows = [
        {
            "task_id": "one",
            "arm": arm,
            "evidence_recall": 0,
            "agent_result": {"test_passed": None, "resolved": state},
        }
        for arm, state in (("on", True), ("off", None))
    ]
    report = paired_comparison({"noise_levels": {"high": rows}}, arm_on="on", arm_off="off")
    assert report["resolved_pairs"] == 0
    assert report["resolved_rate_delta"] is None
    assert report["paired_tasks"] == 0
