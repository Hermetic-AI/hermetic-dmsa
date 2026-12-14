"""失败尝试卡的测试（方案 §4.1: 全部尝试失败时保留排错经验）.

验收口径: 不因缺少成功修复而丢失排错经验; 失败尝试卡附症状、修改与失败
现象, 仅用于提醒复核, 禁止进入已验证修法列表 (outcome 不是 reported_success,
不登记 episode_versions); 后续真正的成功修复独立成卡, 失败卡不被取代。
"""

from __future__ import annotations

from pathlib import Path

from dmsa.memory import CodingMemory, SearchPolicy, SourceMessage

PATCH = (
    "--- a/src/cache.py\n+++ b/src/cache.py\n@@ -1,3 +1,3 @@\n"
    " def read_cached():\n-    ttl = 5\n+    ttl = 300  # TTL_GUESS_PATCH\n"
)
FAIL_LINE = "tests/test_cache.py::test_ttl_expiry FAILED\n"
FIX_PATCH = (
    "--- a/src/cache.py\n+++ b/src/cache.py\n@@ -1,3 +1,3 @@\n"
    " def read_cached():\n-    ttl = 5\n+    ttl = 0  # TTL_ZERO_PATCH\n"
)
PASS_LINE = "tests/test_cache.py::test_ttl_expiry PASSED\n"
BUG = "src/cache.py 的过期时间写死了。"


def _cards(mem: CodingMemory, outcome: str | None = None) -> list[dict[str, object]]:
    rows = mem.store.db.execute(
        "SELECT id, text, outcome FROM chunks WHERE user_id='u' AND role='episode'"
        + (" AND outcome=?" if outcome else ""),
        (outcome,) if outcome else (),
    ).fetchall()
    return [dict(row) for row in rows]


def test_all_failed_session_keeps_failed_attempt_card(tmp_path: Path) -> None:
    """正常路径: 全失败会话保留失败尝试卡, 附症状与失败现象."""
    mem = CodingMemory(tmp_path / "db", policy=SearchPolicy(diagnostic_weight=1))
    mem.add("r1", "u", "s", [SourceMessage("user", BUG), SourceMessage("assistant", PATCH)])
    mem.add("r2", "u", "s", [SourceMessage("tool", FAIL_LINE)])
    cards = _cards(mem, "failed_attempt")
    assert len(cards) == 1
    text = str(cards[0]["text"])
    assert "src/cache.py" in text
    assert "test_ttl_expiry" in text
    assert cards[0]["outcome"] == "failed_attempt"
    # 不登记 episode_versions: 不参与已验证修法的生命周期
    assert not mem.store.db.execute(
        "SELECT 1 FROM episode_versions WHERE user_id='u'"
    ).fetchone()
    # 字段级证据已登记（症状/补丁/失败行）
    assert mem.store.db.execute(
        "SELECT COUNT(*) FROM evidence_fields WHERE user_id='u'"
    ).fetchone()[0] >= 2
    mem.close()


def test_failed_attempt_card_is_retrievable(tmp_path: Path) -> None:
    """正常路径: 排错经验可以被检索到, 用于提醒复核."""
    mem = CodingMemory(tmp_path / "db", policy=SearchPolicy(diagnostic_weight=1))
    mem.add("r1", "u", "s", [SourceMessage("user", BUG), SourceMessage("assistant", PATCH)])
    mem.add("r2", "u", "s", [SourceMessage("tool", FAIL_LINE)])
    hits = mem.search("cache 过期时间", "u", 5)
    assert hits
    assert any("ttl" in str(hit.content).lower() or "cache" in str(hit.content).lower()
               for hit in hits)
    mem.close()


def test_later_success_creates_verified_card_independently(tmp_path: Path) -> None:
    """边界条件: 后续真正的成功修复独立成卡, 失败卡不被取代、不被标记成功."""
    mem = CodingMemory(tmp_path / "db", policy=SearchPolicy(diagnostic_weight=1))
    mem.add("r1", "u", "s", [SourceMessage("user", BUG), SourceMessage("assistant", PATCH)])
    mem.add("r2", "u", "s", [SourceMessage("tool", FAIL_LINE)])
    mem.add("r3", "u", "s", [SourceMessage("assistant", FIX_PATCH)])
    mem.add("r4", "u", "s", [SourceMessage("tool", PASS_LINE)])
    outcomes = {str(row["outcome"]) for row in _cards(mem)}
    assert outcomes == {"failed_attempt", "reported_success"}
    # 成功卡登记 episode_versions, 失败卡没有
    versions = mem.store.db.execute(
        "SELECT card FROM episode_versions WHERE user_id='u'"
    ).fetchall()
    assert len(versions) == 1
    mem.close()
