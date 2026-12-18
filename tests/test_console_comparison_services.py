"""本机记忆服务接入与 Qwen 答题格式回归。"""

import asyncio
from pathlib import Path
from typing import Any

import httpx
import pytest

from benchmarks.comparison.evaluate import chat, evaluate
from benchmarks.vertical import external_backends
from dmsa.errors import ConsoleError
from tests.console_support import make_client


@pytest.mark.parametrize("arm", ["mem0", "memobase"])
def test_service_requires_models(tmp_path: Path, arm: str) -> None:
    db = tmp_path / "db"
    db.touch()
    api = make_client(db, tmp_path, allow_jobs=True, allow_writes=True)
    reg = api.post("/api/systems", json={"adapter_type": "local_python", "name": arm})
    assert reg.json()["connection"]["arm"] == arm
    assert api.post(f"/api/systems/{reg.json()['id']}/dry-run").status_code == 403


@pytest.mark.parametrize("fail", [True, False])
def test_service_lifecycle(monkeypatch: pytest.MonkeyPatch, fail: bool) -> None:
    calls: list[str] = []

    class Backend:
        def reset(self, scope: str) -> None:
            calls.append("reset-" + scope)

        def add_session(self, scope: str, messages: Any, session_id: str) -> None:
            assert scope == session_id == "sandbox"
            assert messages == [{"role": "user", "content": "hello"}]
            calls.append("add")

        def search(self, scope: str, query: str, limit: int) -> list[Any]:
            calls.append("search")
            if fail:
                raise ConsoleError("unavailable")
            return [external_backends.ExternalHit("1", "hello")]

        def close(self) -> None:
            calls.append("close")

    monkeypatch.setattr(external_backends, "build_backend", lambda arm, timeout: Backend())
    config = {"adapter_type": "local_python", "connection": {"arm": "mem0"}, "default_params": {}}
    case = {"case_id": "c", "sessions": ["hello"], "query": "q", "ground_truth": "hello"}
    result = asyncio.run(evaluate(config, case, "sandbox", {}, retry=True))
    assert result["status"] == ("failed" if fail else "success")
    assert calls == ["reset-sandbox", "add", "search", "reset-sandbox", "close"]


@pytest.mark.parametrize("answer", ["<think>notes</think>\n1", "1", "<think>incomplete"])
def test_judge_content(answer: str) -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        assert b"/no_think" in request.content
        return httpx.Response(200, json={"choices": [{"message": {"content": answer}}]})

    async def run() -> str:
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            usage = {"prompt": 0, "completion": 0, "total": 0}
            return await chat(client, "qwen3:8b", "judge", {}, usage)

    if answer.endswith("1"):
        assert asyncio.run(run()) == "1"
    else:
        with pytest.raises(ConsoleError):
            asyncio.run(run())
