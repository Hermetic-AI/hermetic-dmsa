"""Ollama 模型模板溯源：检测 system role 是否可能被 Modelfile 丢弃.

只读取本机 ``/api/show``，不修改模型、不拉取权重。模板含 ``.System`` 或
``.Messages`` 时才认为可能渲染 system；仅有 ``{{ .Prompt }}`` 的模板会把
chat 请求压成单条 user prompt，system 指令不会进入模型上下文。
"""

from __future__ import annotations

import hashlib
from typing import Any

import requests

from benchmarks.vertical.errors import VerticalEvalError

DEFAULT_OLLAMA_URL = "http://127.0.0.1:11434"


def inspect_model(
    base_url: str,
    model: str,
    timeout: int = 30,
    *,
    digest: str = "",
) -> dict[str, Any]:
    """返回模型摘要、模板哈希与 system 渲染能力；请求失败显式报错."""
    try:
        response = requests.post(
            f"{base_url.rstrip('/')}/api/show",
            json={"name": model},
            timeout=timeout,
        )
        response.raise_for_status()
        payload = response.json()
    except (requests.RequestException, ValueError) as exc:
        raise VerticalEvalError(f"ollama show failed for {model}: {exc}") from exc
    template = str(payload.get("template") or "")
    model_info = payload.get("model_info") if isinstance(payload.get("model_info"), dict) else {}
    details = payload.get("details") if isinstance(payload.get("details"), dict) else {}
    model_digest = str(
        payload.get("digest")
        or details.get("digest")
        or payload.get("model")
        or digest
    )
    system_rendered = ".System" in template or ".Messages" in template
    return {
        "model": model,
        "digest": model_digest,
        "modified_at": payload.get("modified_at"),
        "parent_model": details.get("parent_model"),
        "template_sha256": hashlib.sha256(template.encode("utf-8")).hexdigest(),
        "template_chars": len(template),
        "system_role_rendered": system_rendered,
        "system_delivery": "chat_role" if system_rendered else "dropped_use_embedded_prompt",
        "parameter_count": model_info.get("general.parameter_count"),
        "note": (
            "模板含 .System/.Messages；仍应以实际请求为准。"
            if system_rendered
            else "TEMPLATE 不引用 .System/.Messages，system role 指令会被丢弃。"
        ),
    }


def resolve_system_delivery(requested: str, system_role_rendered: bool) -> str:
    """决定实际送达方式；auto 在无 system 模板时切换 embedded."""
    if requested in ("chat_role", "embedded", "embedded_user_only"):
        return requested
    if requested != "auto":
        raise VerticalEvalError(f"unsupported system delivery: {requested}")
    return "chat_role" if system_role_rendered else "embedded"


def system_delivery_flags(delivery: str) -> tuple[bool, bool]:
    """把送达模式映射为 (嵌入 user 文本, 发送 system role)."""
    if delivery not in ("chat_role", "embedded", "embedded_user_only"):
        raise VerticalEvalError(f"unsupported system delivery: {delivery}")
    return delivery != "chat_role", delivery != "embedded_user_only"


def _tag_digests(base_url: str) -> dict[str, str]:
    """从 /api/tags 读取模型 digest；不可用时返回空映射."""
    try:
        response = requests.get(f"{base_url.rstrip('/')}/api/tags", timeout=30)
        response.raise_for_status()
        payload = response.json()
    except (requests.RequestException, ValueError):
        return {}
    items = payload.get("models") if isinstance(payload, dict) else None
    if not isinstance(items, list):
        return {}
    return {
        str(item.get("name")): str(item.get("digest"))
        for item in items
        if isinstance(item, dict) and item.get("name") and item.get("digest")
    }


def inspect_models(base_url: str, models: list[str]) -> dict[str, Any]:
    """批量溯源并补充 /api/tags digest；单个 show 失败显式报错."""
    digests = _tag_digests(base_url)
    return {
        model: inspect_model(base_url, model, digest=digests.get(model, ""))
        for model in models
    }
