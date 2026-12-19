"""条件排序和跨字段检索回归。"""

from unittest.mock import Mock

import httpx
import pytest

from benchmarks.comparison.field_search import conflicts, select_hits
from benchmarks.comparison.retrieval import RetrievalAdapter
from dmsa.console.comparison.profiles import profile
from dmsa.console.comparison.store import Json
from dmsa.errors import ConsoleError
from dmsa.memory import SearchHit


def test_owner_expiry_and_unknown() -> None:
    hits = [SearchHit("x", "同事的行程", 1), SearchHit("y", "我的行程", 0)]
    assert select_hits("我的行程", hits, {}, {}, None, 2, None) == hits[::-1]
    assert select_hits("行程", hits, {}, {}, None, 2, None) == hits
    assert conflicts("去程", "回程", None) == ["scope"]
    assert conflicts("权限", "有效至2025-03-10", "2025-03-11") == ["expired"]
    assert not conflicts("权限", "有效至2025-03-10", "2025-03-10")
    assert not conflicts("之前的权限", "已作废", None)


def test_probe_requires_origin_quote_and_bound_state() -> None:
    first = SearchHit("a", "默认语言用中文", 1)
    second = SearchHit("b", "语言改为英文", 0)
    other = SearchHit("c", second.content, 0)
    positions = {"a": 1, "b": 2, "c": 3}
    fields: Json = {"name": "语言", "kind": "enum", "state": "bound", "quote": second.content}
    log: Json = {"messages": [{"origin": 2, "fields": [fields]}]}
    for candidates in ([], [other], [SearchHit("b", "错误原文", 0)]):
        assert select_hits(
            "语言", [first], positions, log, None, 2, Mock(return_value=candidates)
        ) == [first]
    assert select_hits("语言", [first], positions, log, None, 2, lambda _: [second] * 2) == [
        first,
        second,
    ]
    assert log["added"] == 1
    assert select_hits("语言", [first], positions, log, None, 1, lambda _: [second]) == [first]
    fields["state"] = "unknown"
    assert select_hits("语言", [first], positions, log, None, 2, lambda _: [second]) == [first]


def test_anchor_and_tier() -> None:
    hits = [SearchHit("a", "语言中文", 1), SearchHit("b", "语言英文", 0)]
    log: Json = {
        "messages": [
            {
                "origin": i,
                "fields": [
                    {
                        "name": "语言",
                        "kind": "enum",
                        "state": "bound",
                        "quote": h.content,
                        "value": h.content[-2:],
                    }
                ],
            }
            for i, h in enumerate(hits)
        ]
    }
    positions = {"a": 0, "b": 1}
    assert select_hits("英文语言", hits, positions, log, None, 2, None) == hits[::-1]
    assert select_hits("设置", hits[:1], positions, log, None, 2, lambda _: hits) == hits
    for mode in ("aware", "recall"):
        with pytest.raises(ConsoleError):
            profile({"adaptive_schema": mode, "reranker": "qwen3-8b"})


@pytest.mark.asyncio
@pytest.mark.parametrize(("mode", "expected"), [("aware", 0), ("recall", 1)])
async def test_real_lookup(mode: str, expected: int, monkeypatch: pytest.MonkeyPatch) -> None:
    """真实检索器回查原件，字段只用于产生检索词。"""
    monkeypatch.setattr("benchmarks.comparison.retrieval.digest", Mock(return_value="test"))
    monkeypatch.setattr("benchmarks.comparison.retrieval.collect", Mock())
    config = {
        "connection": {"retrieval": {"adaptive_schema": mode}},
        "default_params": {"top_k": 5},
    }
    async with httpx.AsyncClient() as client:
        adapter = RetrievalAdapter(config, client)
        try:
            await adapter.ingest(
                "team", [{"role": "user", "content": "周一出发"}], {"indices": [7], "sessions": [0]}
            )
            adapter.audit["conditions"] = {
                "messages": [
                    {
                        "origin": 7,
                        "fields": [
                            {"state": "bound", "name": "行程", "kind": "enum", "quote": "周一出发"}
                        ],
                    }
                ]
            }
            result = await adapter.search("team", "行程", {"top_k": 5})
            assert adapter.audit["conditions"]["added"] == expected
            assert len(result) == expected
            assert adapter.origins == [7] * expected
        finally:
            await adapter.reset("team")
