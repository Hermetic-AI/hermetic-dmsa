"""双字增量索引和旧路径使用相同的可见性、预算与排序。"""

from collections.abc import Iterator

import pytest

from dmsa.errors import ConfigError
from dmsa.memory import AsOf, CodingMemory, SourceMessage, retrieval_trial
from dmsa.memory.coding.bigrams import recall_pairs
from dmsa.memory.coding.pair_store import install, postings


@pytest.fixture
def memory() -> Iterator[CodingMemory]:
    mem = CodingMemory(":memory:")
    try:
        mem.add("a", "u", "a", [SourceMessage("user", "酒店接送，酒店服务。")])
        yield mem
    finally:
        mem.close()


def test_install_and_update(memory: CodingMemory) -> None:
    """老数据回填、增量写入、跨分区、历史限额以及删除。"""
    store = memory.store
    install(store.db)
    memory.add("b", "u", "b", [SourceMessage("user", "酒店接送机场服务。")])
    memory.add("c", "v", "c", [SourceMessage("user", "酒店接送机场服务。")])
    for user, at in [("u", None), ("u", AsOf(revision=1)), ("v", None)]:
        old = recall_pairs(store, user, "酒店接送机场服务", (), 1, at)
        store.pair_index = None
        with retrieval_trial(incremental=True):
            assert old == recall_pairs(store, user, "酒店接送机场服务", (), 1, at)
            assert len(old) == 1
            assert store.pair_index is None
    store.delete_scope("u")
    assert postings(store.db, "u", ["酒店"]) == {}
    assert postings(store.db, "v", ["酒店"])


def test_rollback(memory: CodingMemory) -> None:
    """事务回滚带走双字表的变化，安装操作不提交调用方事务。"""
    db = memory.store.db
    install(db)
    db.execute("DELETE FROM chunks")
    assert postings(db, "u", ["酒店"]) == {}
    with pytest.raises(ConfigError):
        install(db)
    db.rollback()
    assert postings(db, "u", ["酒店"])


def test_fallback(memory: CodingMemory) -> None:
    """没回填或缺少就绪标记时不使用半成品。"""
    store = memory.store
    assert postings(store.db, "u", ["酒店"]) is None
    install(store.db)
    store.db.execute("DELETE FROM trial_pair_state")
    store.db.execute("DELETE FROM trial_pairs")
    with retrieval_trial(incremental=True):
        assert recall_pairs(store, "u", "酒店", (), 1, None)
        assert store.pair_index is not None
