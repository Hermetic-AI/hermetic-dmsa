"""受部署方约束的模型请求。"""

import hashlib
import importlib
import math
import os
import re
from typing import Any
from urllib.parse import urlsplit

from dmsa.errors import ConfigError


def endpoint(alias: str) -> tuple[str, str]:
    """凭据与地址成对绑定，拒绝浏览器指定任意目标。"""
    if not re.fullmatch("[A-Z][A-Z0-9_]{0,39}", alias):
        raise ConfigError("连接别名无效")
    prefix = "DMSA_GATEWAY_" + alias
    url = os.getenv(prefix + "_URL", "").rstrip("/")
    u = urlsplit(url)
    if (
        not u.hostname
        or u.username is not None
        or u.query
        or u.fragment
        or not (
            u.scheme == "https"
            or (u.scheme == "http" and u.hostname in ("localhost", "127.0.0.1", "::1"))
        )
    ):
        raise ConfigError("请配置受信任的 HTTPS 服务或本机接口")
    key = os.getenv(prefix + "_KEY", "")
    if not key and os.getenv(prefix + "_KEYRING") == "1":
        key = _vault().get_password("dmsa-gateway", _account(alias, url)) or ""
    return url, key


def _account(alias: str, url: str) -> str:
    return alias + "-" + hashlib.sha256(url.encode()).hexdigest()


def _vault() -> Any:
    """只接受操作系统凭据服务，禁止明文回退。"""
    try:
        vault = importlib.import_module("keyring").get_keyring()
        if type(vault).__module__ in {
            "keyring.backends.Windows",
            "keyring.backends.macOS",
            "keyring.backends.SecretService",
        }:
            return vault
    except ImportError as exc:
        raise ConfigError("未安装凭据服务") from exc
    raise ConfigError("没有受支持的系统凭据服务")


def save_key(alias: str, secret: str) -> None:
    """在部署方显式允许时保存服务凭据。"""
    prefix = "DMSA_GATEWAY_" + alias
    if (
        os.getenv(prefix + "_KEYRING") != "1"
        or os.getenv(prefix + "_KEY")
        or not secret.strip()
        or len(secret) > 4096
        or not secret.isprintable()
    ):
        raise ConfigError("此连接不接受密钥写入")
    try:
        url, _ = endpoint(alias)
        _vault().set_password("dmsa-gateway", _account(alias, url), secret)
    except Exception as exc:
        raise ConfigError("系统凭据不可用") from exc


def call(model: dict[str, Any], data: dict[str, Any], discover: bool = False) -> Any:
    """转换供应商报文，限制重定向，不返回供应商错误正文。"""
    try:
        import httpx

        url, key = endpoint(model["connection"])
        proto = model["protocol"]
        headers = {"Authorization": "Bearer " + key} if key else {}
        path = "/models"
        if proto == "ollama":
            path = "/api/tags"
        elif proto == "anthropic":
            path = "/v1/models"
            headers = {"x-api-key": key, "anthropic-version": "2023-06-01"}
        elif proto == "gemini":
            path = "/v1beta/models"
            headers = {"x-goog-api-key": key}
        with httpx.Client(
            timeout=model.get("timeout", 60), trust_env=False, follow_redirects=False
        ) as client:
            if discover:
                listing = client.get(url + path, headers=headers).raise_for_status().json()
                return [
                    str(x.get("id") or x["name"]).removeprefix("models/")
                    for x in listing.get("data", listing.get("models", []))
                ]
            name = model["model"]
            payload: dict[str, Any] = {"model": name}
            kind = model["kind"]
            if kind == "embedding":
                texts = data["input"]
                if (
                    not isinstance(texts, list)
                    or not 0 < len(texts) <= 64
                    or not all(isinstance(t, str) and t.strip() for t in texts)
                ):
                    raise ConfigError("输入文本无效")
                path = "/api/embed" if proto == "ollama" else "/embeddings"
                payload["input"] = texts
            else:
                messages = data["messages"]
                if (
                    not isinstance(messages, list)
                    or not messages
                    or not all(
                        m["role"] in ("system", "user", "assistant")
                        and isinstance(m["content"], str)
                        for m in messages
                    )
                ):
                    raise ConfigError("对话格式错误")
                messages = [{"role": m["role"], "content": m["content"]} for m in messages]
                limit = model["tokens"]
                path = "/chat/completions"
                payload.update(messages=messages, max_tokens=limit)
                if proto == "ollama":
                    path = "/api/chat"
                    payload = {
                        "model": name,
                        "messages": messages,
                        "stream": False,
                        "options": {"num_predict": limit},
                    }
                elif proto == "responses":
                    path = "/responses"
                    payload = {
                        "model": name,
                        "input": messages,
                        "max_output_tokens": limit,
                        "store": False,
                    }
                elif proto == "anthropic":
                    path = "/v1/messages"
                    if messages[0]["role"] == "system":
                        payload["system"] = messages.pop(0)["content"]
                elif proto == "gemini":
                    path = f"/v1beta/models/{name}:generateContent"
                    payload = {"generationConfig": {"maxOutputTokens": limit}}
                    if messages[0]["role"] == "system":
                        payload["systemInstruction"] = {
                            "parts": [{"text": messages.pop(0)["content"]}]
                        }
                    payload["contents"] = [
                        {
                            "role": "model" if m["role"] == "assistant" else "user",
                            "parts": [{"text": m["content"]}],
                        }
                        for m in messages
                    ]
            result = (
                client.post(url + path, headers=headers, json=payload).raise_for_status().json()
            )
            if kind == "embedding":
                if proto == "ollama":
                    vectors = result["embeddings"]
                else:
                    ordered = sorted(result["data"], key=lambda x: x["index"])
                    if [x["index"] for x in ordered] != list(range(len(texts))):
                        raise ConfigError("向量顺序错误")
                    vectors = [x["embedding"] for x in ordered]
                if len(vectors) != len(texts) or any(
                    len(v) != model["dimension"] or not all(math.isfinite(n) for n in v)
                    for v in vectors
                ):
                    raise ConfigError("向量维度或条数错误")
                return vectors
            if proto == "ollama":
                text = result["message"]["content"]
            elif proto == "responses":
                text = "".join(
                    c["text"]
                    for item in result["output"]
                    for c in item.get("content", [])
                    if c["type"] == "output_text"
                )
            elif proto == "anthropic":
                text = "".join(c["text"] for c in result["content"] if c["type"] == "text")
            elif proto == "gemini":
                text = result["candidates"][0]["content"]["parts"][0]["text"]
            else:
                text = result["choices"][0]["message"]["content"]
            if isinstance(text, str) and text.strip():
                return text.strip()
    except Exception as exc:
        raise ConfigError("模型请求失败，请检查服务、凭据与响应格式") from exc
    raise ConfigError("模型未返回文本")
