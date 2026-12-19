"""检索候选策略的隔离和真实召回测试。"""

import pytest

from dmsa.errors import InvalidConfigValueError
from dmsa.memory import CodingMemory, SearchPolicy, SourceMessage, retrieval_trial
from dmsa.memory.coding.recall import ChannelRecall, merge_channels
from dmsa.memory.coding.tokenize import query_terms


@pytest.mark.parametrize("position", [0, 35, 70])
def test_order_number(position: int) -> None:
    words = [f"item{i}" for i in range(70)]
    words.insert(position, "ＡＢ－２０４８")
    query = " ".join(words)
    m = CodingMemory(
        ":memory:", policy=SearchPolicy(scope_revision=1, support_state=1, dense_weight=0)
    )
    try:
        for key in ("AB-2046", "AB-20480", "AB-2048"):
            m.add(key, "u", key, [SourceMessage("user", "订单编号 " + key + "，收件人小陈。")])
        with retrieval_trial(protect=True):
            assert "AB-2048" in query_terms(query)
            assert len(query_terms(query)) <= 64
            assert "AB-2048，" in m.search(query, "u", 5)[0].content
            assert not m.search(query, "v", 5)
            with retrieval_trial():
                assert "AB-2048" not in query_terms(query)
        assert not query_terms("ＡＢ－２０４８")
    finally:
        m.close()


@pytest.mark.parametrize("doc", ["ＡＢ－２０４８", "AB‑2048", "AB–2048"])
def test_document_alias(doc: str) -> None:
    """字宽和连接符别名能找回未修改的原件。"""
    memory = CodingMemory(":memory:", policy=SearchPolicy(dense_weight=0))
    try:
        with retrieval_trial(protect=True):
            memory.add("1", "u", "s", [SourceMessage("user", doc)])
            assert doc in memory.search("AB-2048", "u", 1)[0].content
    finally:
        memory.close()


def test_long_symbol_budget() -> None:
    """报错码、函数名与尾部问题不能被低信息词耗尽预算。"""
    query = " ".join(
        [
            *(f"filler{i}" for i in range(80)),
            "E1042 refreshToken run() 仅限 不再",
            *(f"item{i}" for i in range(80)),
            "verify",
        ]
    )
    with retrieval_trial(protect=True):
        terms = query_terms(query)
    assert len(terms) <= 64
    assert {"E1042", "refreshToken", "run", "仅限", "不再", "verify"} <= set(terms)


def test_invalid_trial() -> None:
    with pytest.raises(InvalidConfigValueError), retrieval_trial(grouped=1):  # type: ignore[arg-type]
        pytest.fail("invalid setting was accepted")


def test_lexical_group() -> None:
    channels = {k: ChannelRecall(k, 1.0, ("old", "new")) for k in ("sparse", "cjk2")}
    channels["dense"] = ChannelRecall("dense", 1.0, ("new", "old"))
    with retrieval_trial(grouped=True):
        scores = merge_channels(channels)
        assert scores["new"] == scores["old"]
    raw = merge_channels(channels)
    assert raw["new"] < raw["old"]
