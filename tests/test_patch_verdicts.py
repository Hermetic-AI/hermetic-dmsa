"""Exercise multi-edit provenance through the competition HTTP contract, migration and replay."""

from fastapi.testclient import TestClient

from dmsa.mcp_server.http.app import create_app
from dmsa.memory import CodingMemory, SourceMessage
from dmsa.memory.coding.episodes import build_episodes
from dmsa.memory.coding.temporal import AsOf


def edit(name: str) -> str:
    return f"{chr(96) * 3}py path={name}.py\ndef {name}(): return 2\n{chr(96) * 3}"


def test_http_cache_verified_then_ui_unknown(tmp_path):
    mem = CodingMemory(tmp_path / "cards.db")
    http = TestClient(create_app(mem, "test"))
    headers = {"Authorization": "Bearer test"}
    payload = {
        "request_id": "r",
        "user_id": "u",
        "session_id": "s",
        "messages": [
            {"role": "user", "content": "cache bug"},
            {"role": "assistant", "content": edit("cache")},
            {"role": "tool", "content": "tests/test_cache.py::test_value PASSED"},
            {"role": "assistant", "content": edit("ui")},
        ],
    }
    for _ in range(2):
        assert http.post("/add", json=payload, headers=headers).is_success
    cards = [r for r in mem.store.rows("u") if r["role"] == "episode"]
    assert len(cards) == 1
    assert cards[0]["paths"] == "cache.py"
    assert next(r for r in mem.store.rows("u") if "path=ui.py" in r["text"])["outcome"] == "unknown"
    fields = mem.store.db.execute(
        "SELECT f.field,m.content,f.start,f.end FROM evidence_fields f "
        "JOIN chunks c ON c.id=f.chunk JOIN messages m ON m.id=c.message_id WHERE f.card=?",
        (cards[0]["id"],),
    ).fetchall()
    spans = {k: body[lo:hi] for k, body, lo, hi in fields}
    assert spans["patch"] == edit("cache")
    assert spans["validation"].endswith("PASSED")
    response = http.post(
        "/search", json={"query": "cache bug", "user_id": "u", "top_k": 10}, headers=headers
    )
    assert "[episode]" in response.text
    mem.add("2", "u", "s", [SourceMessage("tool", "test_ui.py::test_width PASSED")])
    mem.add("3", "u", "s", [SourceMessage("tool", "test_cache.py::test_value FAILED")])
    rows = {r["paths"]: r["outcome"] for r in mem.store.rows("u") if r["role"] == "episode"}
    assert rows == {"ui.py": "reported_success", "cache.py": "superseded"}
    assert (
        mem.store.rows_by_ids("u", (cards[0]["id"],), AsOf(revision=1))[0]["outcome"]
        == "reported_success"
    )
    for revision, active in ((1, True), (3, False)):
        viewed = http.post(
            "/search",
            json={"query": "cache bug", "user_id": "u", "top_k": 10, "known_at_revision": revision},
            headers=headers,
        )
        assert viewed.is_success
        assert (cards[0]["id"] in {hit["id"] for hit in viewed.json()["data"]}) == active
    mem.close()


def test_ambiguous_unnamed_and_separate_results():
    history = (SourceMessage("assistant", edit("cache")), SourceMessage("assistant", edit("ui")))
    assert not build_episodes((*history, SourceMessage("tool", "1 passed")))
    mixed = SourceMessage("tool", "test_cache.py::test_key PASSED\ntest_ui.py::test_width FAILED")
    assert [card.patch_path for card in build_episodes((*history, mixed))] == ["cache.py"]
    assert (
        len(build_episodes((*history, SourceMessage("tool", "test_cache.py: 1 passed, 0 failed"))))
        == 1
    )


def test_upgrade_discovers_session_without_old_cards(tmp_path):
    path = tmp_path / "legacy.db"
    mem = CodingMemory(path)
    # Simulate pre-v3 storage containing only the raw history.
    mem.add(
        "r",
        "u",
        "s",
        [
            SourceMessage("assistant", edit("cache")),
            SourceMessage("tool", "test_cache.py PASSED"),
            SourceMessage("assistant", edit("ui")),
        ],
    )
    db = mem.store.db
    with db:
        db.execute("DELETE FROM evidence_fields")
        db.execute("DELETE FROM episode_versions")
        db.execute(
            "DELETE FROM exact_terms WHERE chunk_id IN(SELECT id FROM chunks WHERE role='episode')"
        )
        db.execute("DELETE FROM chunks WHERE role='episode'")
        db.execute("DELETE FROM metadata WHERE key='field_provenance_v3'")
    mem.close()
    for _ in range(2):
        mem = CodingMemory(path)
        assert len([r for r in mem.store.rows("u") if r["role"] == "episode"]) == 1
        mem.close()


def test_two_verified_patches_in_one_message_have_separate_original_spans():
    body = (
        edit("cache")
        + "\ntest_cache.py::test_value PASSED\n"
        + edit("ui")
        + "\ntest_ui.py::test_color PASSED"
    )
    cards = build_episodes((SourceMessage("assistant", body),))
    assert [card.patch_path for card in cards] == ["cache.py", "ui.py"]
    for card in cards:
        span = next(s for s in card.spans if s.field == "validation")
        assert body[span.start : span.end] == card.validation


def test_unrelated_named_test_summary_does_not_validate_last_edit():
    body = edit("cache") + "\npytest tests/test_ui.py\n1 passed"
    assert not build_episodes((SourceMessage("assistant", body),))
