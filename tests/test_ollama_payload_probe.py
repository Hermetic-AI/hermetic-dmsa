"""Ollama 残缺载荷探测模块的请求组装与响应归一化测试（不触网）。"""

from __future__ import annotations

import io
import json
from typing import Any

import pytest

from benchmarks.coding import ollama_payload_probe as probe
from benchmarks.coding.statement_edits import SCHEMA


def test_payload_variants_only_change_declared_fields() -> None:
    """变体只改声明的字段，其余采样参数与求解器一致。"""
    base = probe._payload("prompt", "model", {"name": "base", "num_predict": 512})
    assert base["format"] is SCHEMA
    assert base["stream"] is False
    assert base["think"] is False
    assert base["options"] == {
        "temperature": 0,
        "seed": 42,
        "num_ctx": 4096,
        "num_predict": 512,
    }

    no_think = probe._payload("prompt", "model", {"name": "x", "num_predict": 512, "think": None})
    assert "think" not in no_think

    no_format = probe._payload(
        "prompt", "model", {"name": "x", "num_predict": 512, "schema": False, "stream": True}
    )
    assert no_format["format"] is None
    assert no_format["stream"] is True

    wide = probe._payload(
        "prompt", "model", {"name": "x", "num_predict": 384, "num_ctx": 8192}
    )
    assert wide["options"]["num_ctx"] == 8192
    assert wide["options"]["num_predict"] == 384


def test_payload_caps_the_replacement_length_without_touching_the_source_schema() -> None:
    """正常路径：max_length 变体只给 replacement 加 maxLength，且不改动传入的 schema。"""
    capped = probe._payload(
        "prompt", "model", {"name": "cap", "num_predict": 512, "max_length": 610}
    )
    item = capped["format"]["properties"]["edits"]["items"]["properties"]
    assert item["replacement"]["maxLength"] == 610
    assert "maxLength" not in SCHEMA["properties"]["edits"]["items"]["properties"]["replacement"]


def test_payload_uses_the_captured_schema_when_one_is_given() -> None:
    """正常路径：传入求解器实际发送的 schema 时按它组装，而不是模块里的旧结构。"""
    captured = {
        "type": "object",
        "properties": {"edits": {"type": "array", "items": {"properties": {"at": {}}}}},
    }
    payload = probe._payload("prompt", "model", {"name": "x", "num_predict": 512}, captured)
    assert payload["format"] is captured


def test_payload_without_schema_ignores_the_cap() -> None:
    """边界：schema=False 的变体没有 format，max_length 不应凭空造出 format。"""
    payload = probe._payload(
        "prompt", "model", {"name": "x", "num_predict": 512, "schema": False, "max_length": 600}
    )
    assert payload["format"] is None


def _fake_urlopen(payload: bytes) -> Any:
    """返回一个只提供 read() 的假响应。"""

    def urlopen(request: Any, timeout: int) -> io.BytesIO:
        assert timeout == probe.TIMEOUT
        return io.BytesIO(payload)

    return urlopen


def test_request_normalizes_non_stream_response(monkeypatch: pytest.MonkeyPatch) -> None:
    """非流式响应带 usage 时如实记录。"""
    body = json.dumps(
        {
            "model": "m",
            "response": "{\"edits\": []}",
            "done": True,
            "done_reason": "stop",
            "prompt_eval_count": 1200,
            "eval_count": 40,
        }
    ).encode()
    monkeypatch.setattr(probe, "urlopen", _fake_urlopen(body))

    result = probe._request("http://x/api/", {"stream": False, "prompt": "p"})

    assert result["has_usage"] is True
    assert result["prompt_eval_count"] == 1200
    assert result["eval_count"] == 40
    assert result["done"] is True
    assert result["done_reason"] == "stop"
    assert result["response_chars"] == len("{\"edits\": []}")
    assert result["stream_lines"] == 1


def test_request_normalizes_stream_response(monkeypatch: pytest.MonkeyPatch) -> None:
    """流式响应拼接分片并取最终分片的 usage。"""
    lines = [
        {"response": "{\"ed", "done": False},
        {"response": "its\": []}", "done": False},
        {
            "response": "",
            "done": True,
            "done_reason": "length",
            "prompt_eval_count": 3400,
            "eval_count": 512,
        },
    ]
    body = b"\n".join(json.dumps(line).encode() for line in lines)
    monkeypatch.setattr(probe, "urlopen", _fake_urlopen(body))

    result = probe._request("http://x/api/", {"stream": True, "prompt": "p"})

    assert result["has_usage"] is True
    assert result["prompt_eval_count"] == 3400
    assert result["eval_count"] == 512
    assert result["done"] is True
    assert result["done_reason"] == "length"
    assert result["response_chars"] == len("{\"edits\": []}")
    assert result["stream_lines"] == 3


def test_request_reports_incomplete_payload(monkeypatch: pytest.MonkeyPatch) -> None:
    """缺 usage 且 done=false 的残缺载荷被如实标记。"""
    body = json.dumps(
        {"model": "m", "created_at": "t", "response": "x" * 758, "done": False}
    ).encode()
    monkeypatch.setattr(probe, "urlopen", _fake_urlopen(body))

    result = probe._request("http://x/api/", {"stream": False, "prompt": "p"})

    assert result["has_usage"] is False
    assert result["prompt_eval_count"] is None
    assert result["done"] is False
    assert result["done_reason"] is None
    assert result["response_chars"] == 758
