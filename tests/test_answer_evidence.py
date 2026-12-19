"""答题前核验证据，失败、冲突和无依据分别处理。"""

import asyncio
from typing import Any

import httpx
import pytest

from benchmarks.comparison.answer_evidence import CHECK, parse, verify
from benchmarks.comparison.evaluate import score
from dmsa.console.comparison.profiles import needs_models, profile
from dmsa.errors import ConsoleError
from dmsa.memory import SearchHit
from dmsa.memory.coding import alias_trial


def test_permissions() -> None:
    """即使没有向量也需要模型权限。"""
    assert needs_models({"retrieval": profile({"reranker": CHECK})})
    for opts in ({"features": {"evidence_sets": 1}}, {"extraction": "rules"}, {"rsi": "shadow"}):
        with pytest.raises(ConsoleError):
            profile({"reranker": CHECK, **opts})


@pytest.mark.parametrize(
    ("sources", "quote"), [([True], "a"), ([0], "a"), ([1, 1], ["a", "a"]), ([1], "b"), ([1], "")]
)
def test_bad_source(sources: list[int], quote: Any) -> None:
    """禁止引用其他序号、伪造摘录和非法排列。"""
    with pytest.raises(ConsoleError):
        parse({"state": "supported", "sources": sources, "quote": quote}, "q", ["a"])


def test_exact() -> None:
    """多条引文要一一对应，编号近似不可冒用。"""
    reply = {"state": "supported", "sources": [2, 1], "quote": ["AB-123", "已送达"]}
    docs = ["已送达", "编号 AB-123"]
    assert parse(reply, "ＡＢ－１２３", docs) == ("supported", [0, 1])
    assert parse(reply, "AB-12", docs) == ("unknown", [])


def test_synonym_retry() -> None:
    """补查只开一次，且不把原答案、评分字段交给核验器。"""

    async def run() -> None:
        audit: dict[str, Any] = {"stages": []}

        def handle(request: httpx.Request) -> httpx.Response:
            assert b"ground_truth" not in request.content
            content = (
                '{"state":"unknown","sources":[]}'
                if "initial_stages" not in audit
                else '{"state":"supported","sources":[1],"quote":"早餐吃粥"}'
            )
            return httpx.Response(200, json={"message": {"content": content}})

        async def lookup() -> list[SearchHit]:
            assert "早餐" in alias_trial.expand("早饭")
            return [SearchHit("b", "早餐吃粥", 1)]

        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
            result = await verify(client, "早饭", [SearchHit("a", "天气", 1)], lookup, audit)
        assert result[0].id == "b"
        assert audit["verification"]["calls"] == 2
        assert not alias_trial.enabled.get()

    asyncio.run(run())


@pytest.mark.parametrize("state", ["unknown", "conflict"])
def test_clarify(state: str) -> None:
    """冲突和无依据不再调用回答模型。"""

    async def run() -> None:
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(lambda req: pytest.fail("unexpected inference"))
        ) as client:
            result = await score(
                client,
                {"answer_model": "unused"},
                {"query": "q", "ground_truth": "x"},
                [],
                {},
                [],
                {"audit": {"verification": {"state": state}}},
            )
            assert "请" in result["prediction"]

    asyncio.run(run())
