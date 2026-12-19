"""注册配置只保存环境变量引用，凭据只在请求发出时解析。"""

from __future__ import annotations

import json
import re
from typing import Any
from urllib.parse import urlsplit

from dmsa.console.comparison.datasets import expression, required
from dmsa.console.comparison.profiles import needs_models, project_profile
from dmsa.console.comparison.store import Json, encode
from dmsa.errors import ConfigError, ConsoleError, ConsoleForbiddenError
from dmsa.local_config import project_params

ENV = re.compile(r"(?:Bearer )?env:([A-Za-z_][A-Za-z_0-9]*)")
SENSITIVE = re.compile(r"auth(?:orization)?$|key$|secret|password|cookie|token$|credential", re.I)
KEY = re.compile(r"(?i)\b(?:bearer\s+(?!env:)[^\s\"']+|sk-[a-z0-9_-]{8,})")
VARIABLE = re.compile(r"\{\{\s*([a-zA-Z0-9_.]+)\s*\}\}")
ACTIONS = ("ingest", "search", "reset")


def clean(value: Any, secrets: tuple[str, ...] = ()) -> Any:
    """递归清理回显凭据，包括错误响应内嵌字符串。"""
    if isinstance(value, dict):
        return {
            clean(k, secrets): "***" if SENSITIVE.search(k) else clean(v, secrets)
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [clean(it, secrets) for it in value]
    if isinstance(value, str):
        for secret in secrets:
            if secret:
                value = value.replace(secret, "***")
        return KEY.sub("***", value)
    return value


def obj(value: Any) -> Json:
    """强制对象形状，避免校验器把原值带回客户端。"""
    if not isinstance(value, dict):
        raise ConsoleError("expected JSON object")
    return value


def safe(value: Any) -> None:
    """拒绝可识别的明文凭据，禁止任意位置插入环境变量。"""
    if isinstance(value, dict):
        for k, v in value.items():
            if SENSITIVE.search(k):
                raise ConsoleError("credentials require env references in headers")
            safe(v)
    elif isinstance(value, list):
        for item in value:
            safe(item)
    elif isinstance(value, str) and ("env:" in value or KEY.search(value)):
        raise ConsoleError("use env references only in credential fields")


def params(raw: Any) -> Json:
    """验证每次执行实际生效的限额。"""
    data = obj(raw)
    safe(data)
    for key, lo, hi in [
        ("top_k", 1, 1000),
        ("concurrency", 1, 32),
        ("ingest_wait_ms", 0, 60000),
        ("timeout_sec", 1, 300),
    ]:
        if key in data and (type(data[key]) is not int or not lo <= data[key] <= hi):
            raise ConsoleError(f"invalid {key}")
    return data


def base_url(raw: Any) -> str:
    """主机固定，禁止 URL 携带账号、查询密钥或模板。"""
    url = required(raw).rstrip("/")
    try:
        parsed = urlsplit(url)
        if (
            parsed.scheme in {"http", "https"}
            and parsed.hostname
            and parsed.username is None
            and not parsed.query
            and not parsed.fragment
            and not any(c in url for c in "\\{}")
            and parsed.port != 0
            and not KEY.search(url)
        ):
            return url
    except ValueError:
        pass
    raise ConsoleError("invalid HTTP base_url")


def connection(raw: Any) -> Json:
    """规范化端点与请求头，拒绝明文认证信息。"""
    cfg = obj(raw)
    headers = dict(obj(cfg.get("headers", {})))
    auth = cfg.get("auth_type", "bearer" if cfg.get("secret_ref") else "none")
    if auth not in ("none", "bearer", "header"):
        raise ConsoleError("unknown auth_type")
    if auth != "none":
        ref = required(cfg.get("secret_ref"))
        if not ENV.fullmatch(ref):
            raise ConsoleError("secret_ref must be env:NAME")
        if auth == "bearer":
            headers["Authorization"] = "Bearer " + ref
        else:
            headers[required(cfg.get("header_name", "X-API-Key"))] = ref
    elif "secret_ref" in cfg:
        raise ConsoleError("unexpected secret_ref")
    for name, value in headers.items():
        if not re.fullmatch("[a-zA-Z0-9-]+", name) or name.lower() in {
            "host",
            "content-length",
            "transfer-encoding",
            "connection",
            "proxy-authorization",
        }:
            raise ConsoleError("invalid header name")
        value = required(value)
        headers[name] = value
        if not ENV.fullmatch(value) and (
            SENSITIVE.search(name)
            or KEY.search(value)
            or "env:" in value
            or "\n" in value
            or "\r" in value
        ):
            raise ConsoleError("use env:NAME for secret headers")
    endpoints = obj(cfg.get("endpoints", {}))
    normalized = {}
    for action in (*ACTIONS, "health"):
        if action == "health" and action not in endpoints:
            continue
        entry = endpoints.get(action, "/" + action)
        if isinstance(entry, str):
            entry = {"path": entry}
        path = required(obj(entry).get("path"))
        method = required(entry.get("method", "GET" if action == "health" else "POST")).upper()
        if (
            method not in {"GET", "POST", "PUT", "DELETE", "PATCH"}
            or not path.startswith("/")
            or path.startswith("//")
            or any(c in path for c in "\\?#")
            or KEY.search(path)
            or "{" in path.replace("{{namespace}}", "")
        ):
            raise ConsoleError("invalid endpoint")
        normalized[action] = {"path": path, "method": method}
    return {"base_url": base_url(cfg.get("base_url")), "headers": headers, "endpoints": normalized}


SERVICE_ARMS = ("mem0", "memobase")


def check_service(config: Json, models: bool) -> None:
    """本地服务写入时会调用模型，沿用控制台的模型开关。"""
    if (
        config["adapter_type"] == "local_python"
        and (config["connection"]["arm"] in SERVICE_ARMS or needs_models(config["connection"]))
        and not models
    ):
        raise ConsoleForbiddenError("model capability required")


def system(body: Json, key: str) -> Json:
    """只持久化已验证字段，禁止页面指定 Python 模块或命令。"""
    kind = body.get("adapter_type")
    mapping = obj(body.get("payload_mapping", {}))
    cfg = obj(body.get("connection", {}))
    safe(mapping)
    if kind == "http_custom":
        cfg = connection(cfg)
        expression(required(mapping.get("search_response_path", "$.memories")))
        for action in ACTIONS:
            template = mapping.get(action + "_body", {"namespace": "{{namespace}}"})
            if "{{namespace}}" not in encode([template, cfg["endpoints"][action]["path"]]):
                raise ConsoleError(f"{action} must include namespace")
    elif kind == "local_python":
        arm = required(cfg.get("arm", body.get("name"))).lower()
        if arm not in ("dmsa", "sparse", "no_memory", *SERVICE_ARMS):
            raise ConsoleError("invalid local arm")
        if "retrieval" in cfg:
            if arm != "dmsa" or set(cfg) != {"arm", "retrieval"}:
                raise ConsoleError("retrieval requires a local DMSA project")
            cfg = {"arm": arm, "retrieval": project_profile(cfg["retrieval"])}
        else:
            cfg = {"arm": arm}
    else:
        raise ConsoleError("invalid adapter_type")
    limits = params(body.get("default_params", {}))
    if kind == "local_python" and "retrieval" in cfg and "default_params" not in body:
        try:
            limits = project_params()
        except ConfigError as exc:
            raise ConsoleError(exc.message) from exc
    data = {
        "id": key,
        "name": required(body.get("name")),
        "version": required(body.get("version", "local")),
        "adapter_type": kind,
        "payload_mapping": mapping,
        "default_params": limits,
    }
    safe(data)
    return dict(data, connection=cfg)


def evaluator(raw: Any, models: bool) -> Json:
    """模型相关请求显式受控，禁止忽略声明的 Judge。"""
    data = obj(raw)
    safe(data)
    if set(data) - {"answer_model", "judge_model", "metrics", "judge", "base_url"}:
        raise ConsoleError("unknown evaluator setting")
    metrics = data.get("metrics", [])
    if not isinstance(metrics, list) or data.get("judge") not in (None, "exact_match"):
        raise ConsoleError("invalid metrics or judge")
    if "llm_judge" in metrics and not data.get("judge_model"):
        raise ConsoleError("judge_model required")
    for k in ("answer_model", "judge_model"):
        if data.get(k):
            required(data[k])
            if not models:
                raise ConsoleForbiddenError("model capability required")
    if "base_url" in data:
        raise ConsoleError("model URL is configured by the operator")
    return data


def public(config: Json) -> Json:
    """保留非敏感配置，隐藏认证值和环境变量名。"""
    payload: Json = json.loads(encode(config))
    headers = payload["connection"].get("headers", {})
    for k, v in headers.items():
        if ENV.fullmatch(v) or k.lower() not in {"accept", "content-type", "user-agent"}:
            headers[k] = "***"
    return payload
