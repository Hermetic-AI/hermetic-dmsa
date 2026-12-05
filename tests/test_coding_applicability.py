"""检索须区分缓存键碰撞、过期和根因不明的症状。"""

import pytest

from dmsa.memory import CodingMemory, SearchPolicy, SourceMessage


@pytest.fixture
def cache_memory(tmp_path):
    """写入有触发条件、回归检查和实际通过记录的历史案例。"""
    memory = CodingMemory(tmp_path / "coding.db", policy=SearchPolicy(applicability=1))
    memory.add(
        "cache-isolation",
        "trial",
        "history",
        [
            SourceMessage("user", "cache returns wrong value when two tenants share a SKU"),
            SourceMessage(
                "assistant",
                "Fix cache overwrite with tenantId + SKU. Regression: write the same SKU "
                "under two tenants and read both back.",
            ),
            SourceMessage("tool", "pytest tests/test_cache.py::test_tenant_isolation PASSED"),
        ],
    )
    yield memory
    memory.close()


def test_search_keeps_applicable_cache_key_evidence(cache_memory):
    hits = cache_memory.search("cache overwrite when two tenants share a SKU", "trial", 5)
    assert any("tenantId + SKU" in hit.content for hit in hits)
    assert any("read both back" in hit.content for hit in hits)
    assert any("test_tenant_isolation" in hit.content for hit in hits)


def test_search_does_not_apply_isolation_fix_to_expiry(cache_memory):
    hits = cache_memory.search(
        "cache TTL and retry when the same tenant hits an expired SKU", "trial", 5
    )
    assert all("tenantId + SKU" not in hit.content for hit in hits)
    assert any("Insufficient evidence" in hit.content for hit in hits)


def test_search_does_not_apply_isolation_fix_without_trigger(cache_memory):
    hits = cache_memory.search("cache returns wrong value", "trial", 5)
    assert all("tenantId + SKU" not in hit.content for hit in hits)
    assert any("Insufficient evidence" in hit.content for hit in hits)

    assert any("write the same SKU under two tenants" in hit.content for hit in hits)
    assert any("request=cache-isolation" in hit.content for hit in hits)


def test_search_checks_an_observed_condition_outside_cache(tmp_path):
    memory = CodingMemory(tmp_path / "coding.db", policy=SearchPolicy(applicability=1))
    try:
        memory.add(
            "writer-rollback",
            "trial",
            "history",
            [
                SourceMessage("tool", "metric=writer mode=rollback expected=clean actual=dirty"),
                SourceMessage("assistant", "Repair writer undo by clearing orphaned keys."),
                SourceMessage("tool", "metric=writer mode=rollback expected=clean actual=clean"),
            ],
        )
        applied = memory.search(
            "writer metric=writer mode=rollback expected=clean actual=dirty", "trial", 10
        )
        rejected = memory.search("writer metric=writer mode=commit", "trial", 10)
        assert any("orphaned keys" in hit.content for hit in applied)
        assert any("Insufficient evidence" in hit.content for hit in rejected)
        assert all("orphaned keys" not in hit.content for hit in rejected)
    finally:
        memory.close()


def test_http_search_applies_policy_and_preserves_repo_scope(cache_memory):
    from fastapi.testclient import TestClient

    from dmsa.gradient.integrated import IntegratedRSI
    from dmsa.gradient.policy import RetrievalPolicy
    from dmsa.mcp_server.http.app import create_app

    policy = RetrievalPolicy().changed(applicability=1)
    with TestClient(
        create_app(cache_memory, "k", IntegratedRSI(cache_memory, frozen=policy)),
        headers={"Authorization": "Bearer k"},
    ) as client:
        added = client.post(
            "/add",
            json={
                "repo": "cache-app",
                "user_id": "u",
                "session_id": "history",
                "request_id": "tenant-repair",
                "messages": [
                    {"role": "user", "content": "cache bug when two tenants share a SKU"},
                    {"role": "assistant", "content": "Fix cache keys using tenantId + SKU."},
                    {
                        "role": "tool",
                        "content": "tests/test_cache.py::test_tenant_isolation PASSED",
                    },
                ],
            },
        )
        assert added.is_success, added.text

        # Keep request context identical except for the repo or question being tested.
        def search(repo, query):
            response = client.post(
                "/search", json={"repo": repo, "user_id": "u", "query": query, "top_k": 6}
            )
            assert response.is_success, response.text
            return response.json()["data"]

        matching = search("cache-app", "cache bug when two tenants share a SKU")
        assert any("tenantId + SKU" in hit["content"] for hit in matching)
        insufficient = search("cache-app", "cache expiry TTL for the same tenant and SKU")
        assert any("Insufficient evidence" in hit["content"] for hit in insufficient)
        assert all("tenantId + SKU" not in hit["content"] for hit in insufficient)
        assert not search("another-app", "cache bug when two tenants share a SKU")


def test_cache_accepts_red_then_green_and_rejects_later_regression(tmp_path):
    def search(messages, db):
        memory = CodingMemory(db, policy=SearchPolicy(applicability=1))
        try:
            memory.add("cache", "user", "history", messages)
            return memory.search("cache overwrite when two tenants share a SKU", "user", 8)
        finally:
            memory.close()

    check = "tests/test_cache.py::test_tenant_isolation"
    history = [
        SourceMessage("user", "cache returns wrong value when two tenants share a SKU"),
        SourceMessage("tool", check + " FAILED"),
        SourceMessage("assistant", "Fix cache overwrite with tenantId + SKU."),
        SourceMessage("tool", check + " PASSED"),
    ]
    repaired = search(history, tmp_path / "good")
    assert any("tenantId + SKU" in hit.content for hit in repaired)
    regressed = search([*history, SourceMessage("tool", check + " FAILED")], tmp_path / "bad")
    assert any("Insufficient evidence" in hit.content for hit in regressed)
    assert all("tenantId + SKU" not in hit.content for hit in regressed)


def test_structured_repair_must_survive_latest_comparable_observation(tmp_path):
    memory = CodingMemory(tmp_path / "writer", policy=SearchPolicy(applicability=1))
    try:
        memory.add(
            "writer",
            "u",
            "s",
            [
                SourceMessage("tool", "metric=writer mode=rollback expected=clean actual=dirty"),
                SourceMessage("assistant", "Repair by clearing orphaned keys."),
                SourceMessage("tool", "metric=writer mode=rollback expected=clean actual=clean"),
                SourceMessage("tool", "metric=writer mode=rollback expected=clean actual=stale"),
            ],
        )
        hits = memory.search(
            "writer metric=writer mode=rollback expected=clean actual=dirty", "u", 8
        )
        assert any("Insufficient evidence" in hit.content for hit in hits)
        assert all("orphaned keys" not in hit.content for hit in hits)
    finally:
        memory.close()
