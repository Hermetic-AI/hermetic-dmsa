"""额外完整词通道只看当前授权分区和时点。"""

import pytest

from dmsa.memory import AsOf, CodingMemory, SourceMessage, capture_search, retrieval_trial
from dmsa.memory.coding.word_trial import word_ids, words

pytest.importorskip("jieba")


def test_words() -> None:
    """完整领域词与否定保留，英文编号另走原通道。"""
    assert "发票抬头" in words("我的发票抬头")
    assert "不" in words("不喝")
    assert not words("ABC-123")


def test_scope() -> None:
    """别的用户与未来的写入不改变历史词频和命中。"""
    memory = CodingMemory(":memory:")
    try:
        memory.add("a", "u", "a", [SourceMessage("user", "发票抬头写云桥。")])
        memory.add("b", "v", "b", [SourceMessage("user", "发票抬头写白云。")])
        memory.add("c", "u", "c", [SourceMessage("user", "发票抬头改为石桥。")])
        db = memory.store.db
        assert len(word_ids(db, "u", "发票抬头", 5, AsOf(revision=1))) == 1
        assert len(word_ids(db, "u", "发票抬头", 5, None)) == 2
        assert not word_ids(db, "unknown", "发票抬头", 5, None)
    finally:
        memory.close()


def test_trace() -> None:
    """真实调用轨迹区分是否开启。"""
    memory = CodingMemory(":memory:")
    try:
        memory.add("a", "u", "a", [SourceMessage("user", "发票抬头写云桥。")])
        for enabled in (True, False):
            with retrieval_trial(segment=enabled), capture_search() as trace:
                memory.search("我的发票抬头", "u", 5)
            assert any(event.stage == "rank.words" for event in trace[0]) == enabled
    finally:
        memory.close()
