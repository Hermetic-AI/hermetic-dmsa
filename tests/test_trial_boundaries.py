"""避免把系统默认日当用户指定日，拒绝近重复覆盖不同的事实。"""

import pytest

from dmsa.memory import CodingMemory, SearchPolicy, SourceMessage, capture_search, retrieval_trial
from dmsa.memory.coding.packing import select_evidence
from dmsa.memory.coding.prepack_trial import Entry


@pytest.mark.parametrize("day", [None, "2025-01-01"])
def test_frame_date(day: str | None) -> None:
    """有显式有效日时只走日历过滤，自动日期仍可走当前意图。"""
    memory = CodingMemory(
        ":memory:", policy=SearchPolicy(scope_revision=1, support_state=1, cjk_bigrams=True)
    )
    try:
        for i, doc in enumerate(["我原来早餐喝牛奶。", "从今天开始早餐改喝红茶。"]):
            memory.add(str(i), "u", str(i), [SourceMessage("user", doc)])
        with retrieval_trial(temporal=True), capture_search() as logs:
            hits = memory.search("我现在早餐喝什么", "u", 5, valid_at=day)
        stages = {e.stage for e in logs[0]}
        assert ("rank.time.dated" if day else "rank.time.current") in stages
        if not day:
            assert "红茶" in hits[0].content
    finally:
        memory.close()


@pytest.mark.parametrize("suffix", ["不批准", "费用 520", "2026-04-01"])
def test_preserve(suffix: str) -> None:
    """近乎相同的正文不能掩盖不同数字、日期、否定。"""
    policy = SearchPolicy(admission_similarity=0.5, redundancy_threshold=0.5)
    memory = CodingMemory(":memory:", policy=policy)
    rows: list[Entry] = []
    try:
        with retrieval_trial(protect=True):
            for i, value in enumerate(["批准", suffix]):
                doc = "北京 差旅 酒店 申请 审核 最终 结果 " + value
                memory.add(str(i), "u", str(i), [SourceMessage("user", doc)])
                rows.append((str(i), 1.0, {"text": doc, "session_id": str(i), "paths": ""}))
            assert len(memory.store.rows("u")) == 2
            assert len(select_evidence(rows, 2, policy)) == 2
    finally:
        memory.close()
