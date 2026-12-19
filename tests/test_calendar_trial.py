"""两个检索入口必须同时约束用户指定的截止日期和显式历史版本。"""

from collections.abc import Iterator
from datetime import datetime

import pytest

from dmsa.memory import AsOf, CodingMemory, SearchPolicy, SourceMessage, retrieval_trial
from dmsa.memory.coding.models import CodingMemoryValidationError


@pytest.fixture
def records() -> Iterator[CodingMemory]:
    m = CodingMemory(
        ":memory:", policy=SearchPolicy(scope_revision=1, support_state=1, cjk_bigrams=True)
    )
    try:
        for day, drink in enumerate(("豆浆", "牛奶", "咖啡"), 1):
            m.add(str(day), "u", str(day), [SourceMessage("user", f"早餐饮品是{drink}。")])
            with m.store.db:
                m.store.db.execute(
                    "UPDATE memory_stats SET created_at=? WHERE chunk_id IN "
                    "(SELECT id FROM chunks WHERE request_id=?)",
                    (int(datetime(2025, 4, day, 23, 59, 59).timestamp()), str(day)),
                )
        yield m
    finally:
        m.close()


@pytest.mark.parametrize("hybrid", [False, True])
def test_cutoff(records: CodingMemory, hybrid: bool) -> None:
    query = "截至2025年4月2日，早餐饮品是什么？"
    with retrieval_trial(temporal=True):
        hits = (
            list(records.search_hybrid(query, "u", 5).hits)
            if hybrid
            else records.search(query, "u", 5)
        )
    assert len(hits) == 2
    assert all("咖啡" not in h.content for h in hits)


def test_known(records: CodingMemory) -> None:
    with retrieval_trial(temporal=True):
        hits = records.search_as_of("截至2025-04-02 早餐饮品", "u", 5, AsOf(revision=1)).hits
    assert len(hits) == 1
    assert "豆浆" in hits[0].content


def test_invalid(records: CodingMemory) -> None:
    with retrieval_trial(temporal=True), pytest.raises(CodingMemoryValidationError):
        records.search("截至2025年2月31日 早餐饮品", "u", 5)
