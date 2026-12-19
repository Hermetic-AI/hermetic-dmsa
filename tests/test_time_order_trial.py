"""时间实验不得将其他场景、未来修订或第三方陈述当作自己的更正。"""

from collections.abc import Iterator

import pytest

from dmsa.memory import (
    AsOf,
    CodingMemory,
    SearchPolicy,
    SourceMessage,
    capture_search,
    retrieval_trial,
)
from dmsa.memory.coding.time_order import intent


@pytest.fixture
def memory() -> Iterator[CodingMemory]:
    m = CodingMemory(
        ":memory:", policy=SearchPolicy(scope_revision=1, support_state=1, cjk_bigrams=True)
    )
    try:
        for i, s in enumerate(("我原来选靠窗座位。", "现在座位改为过道。", "仅这次座位选靠窗。")):
            m.add(str(i), "u", str(i), [SourceMessage("user", s)])
        yield m
    finally:
        m.close()


@pytest.mark.parametrize(
    ("when", "expected"), [("现在", "过道"), ("以前", "原来"), ("这次", "仅这次")]
)
def test_order(memory: CodingMemory, when: str, expected: str) -> None:
    with retrieval_trial(temporal=True), capture_search() as logs:
        hits = memory.search(f"我{when}座位怎么选", "u", 5)
    assert expected in hits[0].content
    assert [e.ids for e in logs[0] if e.stage == "rank.delivery"] == [tuple(h.id for h in hits)]


def test_time_tie_survives_expansion() -> None:
    from dmsa.memory.coding.time_order import sort_expanded

    ids = ["a", "b", "z"]
    with retrieval_trial(temporal=True):
        sort_expanded(ids, {"a": 1.0, "b": 1.0, "z": 0.5}, ["b", "a"])
    assert ids == ["b", "a", "z"]


def test_history(memory: CodingMemory) -> None:
    with retrieval_trial(temporal=True):
        result = memory.search_as_of("我现在座位怎么选", "u", 5, AsOf(revision=1))
    assert len(result.hits) == 1
    assert "原来" in result.hits[0].content


@pytest.mark.parametrize(
    ("q", "mode"), [("座位", "unknown"), ("2025年座位", "dated"), ("以前和现在座位变化", "change")]
)
def test_intent(q: str, mode: str) -> None:
    assert intent(q) == mode


def test_other_person(memory: CodingMemory) -> None:
    q = "他现在的座位怎么选"
    original = memory.search(q, "u", 5)
    with retrieval_trial(temporal=True):
        assert memory.search(q, "u", 5) == original
