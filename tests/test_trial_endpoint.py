"""本地评测别名不能退回公共模型端点。"""

import asyncio

import httpx
import pytest

from benchmarks.comparison.embedding import CHAT, OLLAMA
from benchmarks.comparison.evaluate import chat
from dmsa.errors import ConsoleError


@pytest.mark.parametrize("endpoint", [None, OLLAMA + "/v1", "https://example.invalid/v1"])
def test_endpoint(monkeypatch: pytest.MonkeyPatch, endpoint: str | None) -> None:
    """缺省走回环，地址不匹配在请求前失败。"""
    if endpoint:
        monkeypatch.setenv("OPENAI_BASE_URL", endpoint)
    else:
        monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "example-value")
    seen = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        assert "example-value" not in request.headers.get("Authorization", "")
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

    async def run() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as client:
            await chat(client, CHAT, "test", {}, {"prompt": 0, "completion": 0, "total": 0})

    if endpoint and endpoint != OLLAMA + "/v1":
        with pytest.raises(ConsoleError):
            asyncio.run(run())
        assert seen == []
    else:
        asyncio.run(run())
        assert seen == [OLLAMA + "/v1/chat/completions"]
