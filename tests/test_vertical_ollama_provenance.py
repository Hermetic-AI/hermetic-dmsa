"""Ollama system 模板溯源的正常、异常与边界测试."""

from __future__ import annotations

import pytest

from benchmarks.vertical.errors import VerticalEvalError
from benchmarks.vertical.ollama_provenance import (
    inspect_model,
    resolve_system_delivery,
    system_delivery_flags,
)


class _Response:
    """最小 requests 响应替身."""

    def __init__(self, payload: dict[str, object]) -> None:
        self.payload = payload

    def raise_for_status(self) -> None:
        """模拟成功状态."""

    def json(self) -> dict[str, object]:
        """返回构造的 JSON."""
        return self.payload


def test_prompt_only_template_flags_dropped_system(monkeypatch: pytest.MonkeyPatch) -> None:
    """回归：{{ .Prompt }} 模板必须提示 system 被丢弃."""
    monkeypatch.setattr(
        "benchmarks.vertical.ollama_provenance.requests.post",
        lambda *_args, **_kwargs: _Response(
            {"template": "{{ .Prompt }}", "digest": "abc", "model_info": {}}
        ),
    )
    result = inspect_model("http://127.0.0.1:11434", "m")
    assert result["system_role_rendered"] is False
    assert result["system_delivery"] == "dropped_use_embedded_prompt"
    assert len(result["template_sha256"]) == 64


def test_messages_template_may_render_system(monkeypatch: pytest.MonkeyPatch) -> None:
    """正常路径：引用 .Messages 的标准 chat 模板不被误判."""
    monkeypatch.setattr(
        "benchmarks.vertical.ollama_provenance.requests.post",
        lambda *_args, **_kwargs: _Response(
            {"template": "{{ range .Messages }}{{ .Role }}{{ end }}", "digest": "d"}
        ),
    )
    result = inspect_model("http://x", "m")
    assert result["system_role_rendered"] is True
    assert result["system_delivery"] == "chat_role"


def test_resolve_system_delivery_auto_and_explicit_override() -> None:
    """正常/边界：auto 按模板切换，显式 chat_role 不被静默改写."""
    assert resolve_system_delivery("auto", False) == "embedded"
    assert resolve_system_delivery("auto", True) == "chat_role"
    assert resolve_system_delivery("chat_role", False) == "chat_role"
    assert resolve_system_delivery("embedded", True) == "embedded"
    assert resolve_system_delivery("embedded_user_only", True) == "embedded_user_only"
    with pytest.raises(VerticalEvalError, match="unsupported system delivery"):
        resolve_system_delivery("magic", True)


def test_system_delivery_flags_cover_all_modes() -> None:
    """正常/边界：三种模式分别控制 user 嵌入与 system role."""
    assert system_delivery_flags("chat_role") == (False, True)
    assert system_delivery_flags("embedded") == (True, True)
    assert system_delivery_flags("embedded_user_only") == (True, False)
    with pytest.raises(VerticalEvalError, match="unsupported system delivery"):
        system_delivery_flags("auto")


def test_show_failure_raises_dmsa_error(monkeypatch: pytest.MonkeyPatch) -> None:
    """异常路径：网络失败必须抛 DMSAError 子类，不能静默标为可用."""
    import requests

    def fail(*_args: object, **_kwargs: object) -> None:
        raise requests.ConnectionError("down")

    monkeypatch.setattr("benchmarks.vertical.ollama_provenance.requests.post", fail)
    with pytest.raises(VerticalEvalError, match="ollama show failed"):
        inspect_model("http://x", "m")
