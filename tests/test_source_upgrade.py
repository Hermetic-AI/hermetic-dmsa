"""旧库原文重放、结构化 Edit 及图片词框的回归。"""

import json

from dmsa.memory import CodingMemory, SourceMessage
from dmsa.memory.coding.episodes import build_episode


def test_edit_needs_a_matching_test_and_ignores_predictions():
    edit = SourceMessage(
        "assistant",
        "[tool_use Edit] "
        + json.dumps(
            {"file_path": "src/cache.py", "old_string": "item", "new_string": "tenant, item"}
        ),
    )
    assert (
        build_episode((edit, SourceMessage("tool", "tests/test_clock.py::test_age PASSED"))) is None
    )
    assert (
        build_episode((edit, SourceMessage("assistant", "tests/test_cache.py should pass"))) is None
    )
    card = build_episode((edit, SourceMessage("tool", "tests/test_cache.py::test_key PASSED")))
    assert card is not None
    assert card.patch_path == "src/cache.py"
    assert "+tenant, item" in card.patch_body


def test_legacy_success_flag_is_repaired_after_restart(tmp_path):
    path = tmp_path / "upgrade.db"
    mem = CodingMemory(path)
    mem.add(
        "1",
        "u",
        "s",
        [
            SourceMessage("user", "cache.py is stale"),
            SourceMessage("assistant", "Maybe because TTL in cache.py"),
            SourceMessage("assistant", "\x60\x60\x60py path=cache.py\nreturn id\n\x60\x60\x60"),
            SourceMessage("tool", "tests/test_theme.py::test_color PASSED"),
        ],
    )
    db = mem.store.db
    with db:
        db.execute(
            "DELETE FROM metadata WHERE key IN ('field_provenance_v2','field_provenance_v3')"
        )
        db.execute("UPDATE chunks SET outcome='reported_success' WHERE role='assistant'")
        db.execute(
            "INSERT INTO chunks SELECT 'old-card',user_id,request_id,session_id,'old-mid',"
            "4,0,6,'episode','reported_success',paths,symbols,'legacy',scope FROM chunks LIMIT 1"
        )
    mem.close()
    for _ in range(2):
        mem = CodingMemory(path)
        values = {r["id"]: r["outcome"] for r in mem.store.rows("u")}
        assert values["old-card"] == "legacy_unverified"
        assert {r["outcome"] for r in mem.store.rows("u") if r["role"] == "assistant"} == {
            "unknown"
        }
        assert all(h.id != "old-card" for h in mem.search("legacy", "u", 100))
        mem.close()
