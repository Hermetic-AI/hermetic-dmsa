"""网关跨请求切换与权限回归。"""

from pathlib import Path
from typing import Any

import httpx
import pytest

from dmsa import model_gateway as gateway
from dmsa.gradient import LLMFusion
from tests.console_support import build_store, make_client


def service_setup(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """固定临时配置库与本机替身。"""
    monkeypatch.setenv("DMSA_GATEWAY_DB", str(tmp_path / "gw.sqlite"))
    monkeypatch.setenv("DMSA_GATEWAY_LAB_URL", "http://localhost:11434")
    monkeypatch.setenv("DMSA_GATEWAY_LAB_KEY", "dummy-token")

    def respond(self: httpx.Client, request: httpx.Request, **kw: Any) -> httpx.Response:
        import json

        assert request.headers["authorization"] == "Bearer dummy-token"
        data: dict[str, Any]
        if request.method == "GET":
            data = {"models": [{"name": "alpha"}]}
        elif request.url.path == "/api/embed":
            data = {"embeddings": [[1.0, 0.0]]}
        else:
            data = {"message": {"content": json.loads(request.content)["model"]}}
        return httpx.Response(200, json=data, request=request)

    monkeypatch.setattr(httpx.Client, "send", respond)


def test_switch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """同一个融合对象读取新版本。"""
    from fastapi.testclient import TestClient

    from dmsa.console.app import create_app
    from tests.console_support import make_settings

    settings = make_settings(
        build_store(tmp_path / "mem.sqlite"), tmp_path, allow_models=True, allow_writes=True
    )
    client = TestClient(create_app(settings))
    original = httpx.Client.send
    service_setup(tmp_path, monkeypatch)
    fake = httpx.Client.send

    def dispatch(self: httpx.Client, req: httpx.Request, **kw: Any) -> httpx.Response:
        return (original if isinstance(self, TestClient) else fake)(self, req, **kw)

    monkeypatch.setattr(httpx.Client, "send", dispatch)
    base = "/api/gateway"
    con = {"connection": "LAB", "protocol": "ollama"}
    assert client.post(base + "/discover", json=con).json() == ["alpha"]
    spec = dict(con, tokens=40, dimension=2, timeout=2)
    for i, name in enumerate(("alpha", "beta"), 1):
        assert client.post(base + "/register", json=dict(spec, model=name, kind="chat")).is_success
        release = {"feature": "gradient.fusion", "model": i, "base": i - 1}
        assert not client.post(base + "/publish", json=release).is_success
        assert client.post(
            base + f"/test/{i}", json={"messages": [{"role": "user", "content": "hello"}]}
        ).is_success
        assert client.post(base + "/publish", json=release).is_success
        assert not client.post(base + "/publish", json=release).is_success
        if i == 1:
            fusion = LLMFusion()
        assert fusion._call_llm([]) == name
    assert client.post(
        base + "/register", json=dict(spec, model="vec", kind="embedding")
    ).is_success
    assert client.post(base + "/test/3", json={"input": ["abc"]}).json() == [[1, 0]]
    assert "dummy-token" not in client.get(base).text
    assert gateway.invoke("rsi.explain", {}) is None
    gateway.publish("gradient.fusion", 0, 2)
    assert not gateway.assigned("gradient.fusion")


def test_read_only(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """只读工作台不能调用或发布。"""
    monkeypatch.setenv("DMSA_GATEWAY_DB", str(tmp_path / "gw.sqlite"))
    client = make_client(build_store(tmp_path / "memory.sqlite"), tmp_path)
    assert client.get("/api/gateway").is_success
    for action in ["publish", "register", "test/1", "discover"]:
        assert client.post("/api/gateway/" + action, json={}).status_code == 403


def test_credentials(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """凭据绑定服务地址，不写入目录。"""
    from unittest.mock import Mock

    from dmsa.errors import ConfigError
    from dmsa.model_gateway import transport

    monkeypatch.setenv("DMSA_GATEWAY_DB", str(tmp_path / "gw.sqlite"))
    monkeypatch.setenv("DMSA_GATEWAY_EXAMPLE_URL", "https://example.invalid/v1")
    monkeypatch.delenv("DMSA_GATEWAY_EXAMPLE_KEY", raising=False)
    monkeypatch.delenv("DMSA_GATEWAY_EXAMPLE_KEYRING", raising=False)
    with pytest.raises(ConfigError):
        gateway.save_key("EXAMPLE", "dummy")
    monkeypatch.setenv("DMSA_GATEWAY_EXAMPLE_KEYRING", "1")
    vault = Mock()
    vault.get_password.return_value = None
    monkeypatch.setattr(transport, "_vault", lambda: vault)
    gateway.save_key("EXAMPLE", "dummy")
    vault.set_password.assert_called_once()
    assert "dummy" not in str(gateway.snapshot())
    assert "EXAMPLE" in gateway.snapshot()["connections"]
    monkeypatch.setenv("DMSA_GATEWAY_EXAMPLE_URL", "http://example.invalid")
    with pytest.raises(ConfigError):
        gateway.save_key("EXAMPLE", "dummy")


@pytest.mark.parametrize(
    ("protocol", "response"),
    [
        ("openai", {"choices": [{"message": {"content": "ok"}}]}),
        ("responses", {"output": [{"content": [{"type": "output_text", "text": "ok"}]}]}),
        ("anthropic", {"content": [{"type": "text", "text": "ok"}]}),
        ("gemini", {"candidates": [{"content": {"parts": [{"text": "ok"}]}}]}),
    ],
)
def test_protocol(monkeypatch: pytest.MonkeyPatch, protocol: str, response: dict[str, Any]) -> None:
    """不同协议返回一致的文本。"""
    from dmsa.errors import ConfigError
    from dmsa.model_gateway.transport import call

    monkeypatch.setenv("DMSA_GATEWAY_TEST_URL", "https://example.invalid")

    def reply(self: httpx.Client, request: httpx.Request, **kw: Any) -> httpx.Response:
        return httpx.Response(200, json=response, request=request)

    monkeypatch.setattr(httpx.Client, "send", reply)
    spec = {
        "connection": "TEST",
        "protocol": protocol,
        "model": "demo",
        "kind": "chat",
        "tokens": 20,
    }
    assert call(spec, {"messages": [{"role": "user", "content": "q"}]}) == "ok"
    with pytest.raises(ConfigError):
        call(spec, {"messages": []})


def test_frozen(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """新发布不改变已冻结实验，地址变化则拒绝执行。"""
    from dmsa.errors import ConfigError

    service_setup(tmp_path, monkeypatch)
    body = {"messages": [{"role": "user", "content": "q"}]}
    for i, name in enumerate(["first", "second"], 1):
        gateway.register(
            {
                "connection": "LAB",
                "protocol": "ollama",
                "model": name,
                "tokens": 10,
                "timeout": 5,
                "kind": "chat",
                "dimension": 2,
            }
        )
        gateway.probe(i, body)
        gateway.publish("eval.answer", i, i - 1)
        if i == 1:
            frozen = gateway.freeze("eval.answer")
    assert gateway.invoke("eval.answer", body, frozen=frozen) == "first"
    assert gateway.invoke("eval.answer", body) == "second"
    monkeypatch.setenv("DMSA_GATEWAY_LAB_URL", "https://different.invalid")
    with pytest.raises(ConfigError):
        gateway.invoke("eval.answer", body, frozen=frozen)
