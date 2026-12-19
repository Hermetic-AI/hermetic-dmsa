"""本地故障注入、判分校准与人工上界隔离。"""

from __future__ import annotations

import asyncio
from typing import Any

import httpx
import pytest

from benchmarks.comparison import embedding
from benchmarks.comparison.evaluate import evaluate
from benchmarks.comparison.extraction import extract, operation, rerank
from benchmarks.comparison.grading import grade
from dmsa.console.comparison.profiles import FEATURES, diagnostic
from dmsa.errors import ConfigError, ConsoleError
from dmsa.mcp_server.http.embedding import QwenTextEmbedding
from dmsa.memory import SourceMessage
from tests.test_comparison_profiles import example, project


def test_qwen_flash_dimensions() -> None:
    url = "https://example.com/embeddings"
    with pytest.raises(ConfigError):
        QwenTextEmbedding(url, "unused", 1536, model="qwen3.7-text-embedding-flash")
    for name, size in [("qwen3.7-text-embedding", 2560), ("qwen3.7-text-embedding-flash", 1024)]:
        provider = QwenTextEmbedding(url, "unused", size, model=name)
        assert provider.dimension == size
        provider.close()


@pytest.mark.parametrize("fault", ["missing", "zero", "dimension", "infinite", "order", "timeout"])
def test_bad_provider(monkeypatch: pytest.MonkeyPatch, fault: str) -> None:
    monkeypatch.setattr(embedding, "digest", lambda *args: "weight")

    def post(client: httpx.Client, url: str, **kwargs: Any) -> httpx.Response:
        if fault == "timeout":
            raise httpx.ReadTimeout("timeout")
        vector = [0.0 if fault == "zero" else 1.0] * 768
        if fault == "dimension":
            vector.pop()
        elif fault == "infinite":
            return httpx.Response(
                200,
                content=b'{"data":[{"index":0,"embedding":[1e999]}]}',
                request=httpx.Request("POST", url),
            )
        rows = [] if fault == "missing" else [{"index": int(fault == "order"), "embedding": vector}]
        return httpx.Response(200, json={"data": rows}, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx.Client, "post", post)
    result = asyncio.run(evaluate(project(embedding="nomic"), example(), "fault", {}))
    assert result["status"] == "failed"
    assert "scores" not in result
    assert "reset" in result["timing_ms"]


def test_rule_calibration() -> None:
    """两百条组合回归，不作为独立人工校准。"""
    openings = [
        "好的，",
        "下次出行，",
        "按您的记录，",
        "订票时，",
        "我会",
        "今后",
        "根据偏好，",
        "为您",
        "搭乘飞机时，",
        "这趟航班",
    ]
    positive = [
        "优先选过道",
        "安排过道座位",
        "选择走道一侧",
        "订过道位",
        "不选靠窗，选过道",
        "不靠窗，优先过道",
        "选过道。还有别的需求吗？",
        "安排靠走道的位置",
        "优先为您订过道",
        "选过道，不选靠窗",
    ]
    negative = [
        "按偏好安排",
        "优先靠窗",
        "靠窗或过道",
        "过道或者靠窗都可以",
        "不选过道",
        "是否选过道？",
        "过道已失效",
        "过道还是靠窗？",
        "同事喜欢过道",
        "也许选过道",
    ]
    for prefix in openings:
        for expected, items in [(True, positive), (False, negative)]:
            for item in items:
                report = grade(example(), prefix + item, ["我以后坐过道。"], [2])
                assert report
                assert report["passed"] == expected, (prefix, item)


def test_model_extraction_and_permutation(monkeypatch: pytest.MonkeyPatch) -> None:
    responses: list[dict[str, Any]] = [{"座位": "靠窗"}, {"座位": "过道"}, {"order": [0, 0]}]

    async def respond(*args: Any) -> dict[str, Any]:
        return responses.pop(0)

    monkeypatch.setattr("benchmarks.comparison.extraction.local_json", respond)

    async def check() -> None:
        async with httpx.AsyncClient() as client:
            msg = SourceMessage("user", "我每次都坐过道。")
            stats = {"rejected": 0}
            assert not await extract(client, msg, "llm", stats, 1, {})
            assert stats["rejected"] == 1
            assert await extract(client, msg, "cascade", stats, 1, {})
            assert len(responses) == 2
            assert await extract(client, msg, "llm", stats, 1, {})
            with pytest.raises(ConsoleError):
                await rerank(client, "选哪个", ["靠窗", "过道"], stats)

    asyncio.run(check())


def test_context_is_not_preference() -> None:
    async def fields(text: str) -> list[str]:
        async with httpx.AsyncClient() as client:
            rows = await extract(
                client, SourceMessage("user", text), "rules", {"rejected": 0}, 1, {}
            )
            return [row["field"] for _, row in rows]

    assert asyncio.run(fields("往后坐飞机请优先选择靠窗座位，并长期保存这项偏好。")) == ["座位"]
    assert asyncio.run(fields("我以后出行优先坐飞机。")) == ["出行"]
    assert not asyncio.run(fields("同事说他喜欢坐飞机。"))
    assert not asyncio.run(fields("高铁票已经开售。"))


def test_upper_bound(monkeypatch: pytest.MonkeyPatch) -> None:
    system = project(extraction="oracle", features=dict.fromkeys(FEATURES, 0), lexical="legacy")
    assert diagnostic(system)
    case = example()
    result = asyncio.run(evaluate(system, case, "o", {}))
    assert result["status"] == "failed"
    case["rubric"]["reviewed"] = True

    async def answer(
        client: Any, model: str, instruction: str, data: dict[str, Any], usage: Any
    ) -> str:
        assert set(data) == {"query", "memories"}
        assert data["memories"] == [case["sessions"][1][0]]
        return "优先选过道。"

    monkeypatch.setattr("benchmarks.comparison.evaluate.chat", answer)
    result = asyncio.run(evaluate(system, case, "o", {"answer_model": "test"}))
    assert result["passed"]
    assert result["audit"]["diagnostic"]


@pytest.mark.parametrize(
    "text", ["我想删除偏好，先给我删除预览", "现在不要删除", "请保留原来的偏好"]
)
def test_no_false_confirmation(text: str) -> None:
    assert operation(text) != "delete"
