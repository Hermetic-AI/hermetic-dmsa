"""system role 省略与 user-only 提示送达的传输层测试."""

from __future__ import annotations

from typing import Any

import pytest

from benchmarks.vertical import replay_compare
from benchmarks.vertical.answer_replay import ask_openai
from benchmarks.vertical.qa_text import ask_ollama
from benchmarks.vertical.replay_spec import parse_spec


class _Response:
    """最小 HTTP 响应替身，记录请求 JSON."""

    def __init__(self, body: dict[str, Any]) -> None:
        self.body = body
        self.status_code = 200

    def raise_for_status(self) -> None:
        """模拟成功响应."""

    def json(self) -> dict[str, Any]:
        """返回构造的响应体."""
        return self.body


def test_ask_ollama_omits_system_message_when_none(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """正常路径：None 时 messages 只有 user，避免指令重复."""
    captured: list[dict[str, Any]] = []

    def fake_post(_url: str, *, json: dict[str, Any], **_kwargs: Any) -> _Response:
        captured.append(json)
        return _Response({"message": {"content": "A"}})

    monkeypatch.setattr("benchmarks.vertical.qa_text.requests.post", fake_post)
    ask_ollama("http://x", "m", "Q", system=None, stop=["\n"])
    assert captured[0]["messages"] == [{"role": "user", "content": "Q"}]
    assert captured[0]["options"]["stop"] == ["\n"]


def test_ask_ollama_default_keeps_system_message(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """兼容边界：未传 system 时仍发送默认 system，旧调用方行为不变."""
    captured: list[dict[str, Any]] = []

    def fake_post(_url: str, *, json: dict[str, Any], **_kwargs: Any) -> _Response:
        captured.append(json)
        return _Response({"message": {"content": "A"}})

    monkeypatch.setattr("benchmarks.vertical.qa_text.requests.post", fake_post)
    ask_ollama("http://x", "m", "Q")
    assert captured[0]["messages"][0]["role"] == "system"
    assert captured[0]["messages"][-1] == {"role": "user", "content": "Q"}


def test_ask_openai_omits_system_message_when_none(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """正常路径：OpenAI 兼容协议同样支持仅 user 消息."""
    captured: list[dict[str, Any]] = []

    def fake_post(_url: str, *, json: dict[str, Any], **_kwargs: Any) -> _Response:
        captured.append(json)
        return _Response({"choices": [{"message": {"content": "A"}}]})

    monkeypatch.setattr("benchmarks.vertical.answer_replay.requests.post", fake_post)
    ask_openai("http://x", "m", "Q", api_key="k", system=None, stop=["\n"])
    assert captured[0]["messages"] == [{"role": "user", "content": "Q"}]
    assert captured[0]["stop"] == ["\n"]


def test_replay_user_only_delivery_records_mode_and_omits_role(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """正常路径：replay 嵌入指令且传 system=None，并记录可审计送达模式."""
    captured: list[dict[str, Any]] = []

    def fake_ollama(_url: str, _model: str, prompt: str, **kwargs: Any) -> dict[str, Any]:
        captured.append({"prompt": prompt, "system": kwargs.get("system")})
        return {"answer": "A", "seconds": 0.1}

    monkeypatch.setattr(replay_compare, "ask_ollama", fake_ollama)
    spec = parse_spec(
        {
            "label": "user-only",
            "model": "m",
            "base_url": "http://x",
            "protocol": "ollama",
            "force_answer": True,
            "embed_system_in_prompt": True,
            "send_system_role": False,
        }
    )
    line = {
        "question_id": "q1",
        "question_type": "single-session-user",
        "question": "Q",
        "gold_answer": ["A"],
        "arm": "sparse_evidence",
        "evidence": "E",
    }
    run = replay_compare.run_spec([line], spec)
    assert captured[0]["system"] is None
    assert captured[0]["prompt"].startswith("Instructions: ")
    assert run["system_delivery"] == "embedded_user_only"
    assert run["send_system_role"] is False


def test_replay_stop_at_newline_is_passed_to_transport(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """正常路径：stop_at_newline 转为 stop=["\\n"] 并写入 run 元数据."""
    captured: list[dict[str, Any]] = []

    def fake_ollama(_url: str, _model: str, prompt: str, **kwargs: Any) -> dict[str, Any]:
        captured.append(kwargs)
        return {"answer": "A\nmore", "seconds": 0.1}

    monkeypatch.setattr(replay_compare, "ask_ollama", fake_ollama)
    spec = parse_spec(
        {
            "label": "stop",
            "model": "m",
            "base_url": "http://x",
            "protocol": "ollama",
            "stop_at_newline": True,
        }
    )
    line = {
        "question_id": "q1",
        "question_type": "single-session-user",
        "question": "Q",
        "gold_answer": ["A"],
        "arm": "sparse_evidence",
        "evidence": "E",
    }
    run = replay_compare.run_spec([line], spec)
    assert captured[0]["stop"] == ["\n"]
    assert run["stop_at_newline"] is True
    assert run["stop_strings"] == ["\n"]


def test_replay_rejects_roleless_without_embedded_instructions() -> None:
    """异常路径：省略 system role 却不嵌入指令会静默丢失提示，必须拒绝."""
    spec = parse_spec(
        {
            "label": "bad",
            "model": "m",
            "base_url": "http://x",
            "protocol": "ollama",
            "send_system_role": False,
        }
    )
    with pytest.raises(ValueError, match="requires embed_system_in_prompt=true"):
        replay_compare.run_spec([], spec)
