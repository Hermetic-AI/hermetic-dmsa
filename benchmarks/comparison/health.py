"""批量轻检只读取服务状态、资源清单和本地文件，不创建记忆。"""

from __future__ import annotations

import asyncio
from importlib.util import find_spec

import httpx

from benchmarks.comparison.adapters import HTTPAdapter
from benchmarks.comparison.embedding import CHAT, OLLAMA, ROOT, model_tag
from benchmarks.vertical.external_backends import ExternalBackendError, build_backend
from dmsa.console.comparison.store import Json
from dmsa.errors import ConsoleError


def service_health(arm: str) -> None:
    """使用服务专用只读端点。"""
    backend = build_backend(arm, timeout=5)
    try:
        backend.health()
    finally:
        backend.close()


async def inspect_all(items: list[Json]) -> Json:
    """一批任务共享 Ollama 模型列表，限制网络并发。"""
    gate = asyncio.Semaphore(4)
    tags: asyncio.Task[set[str]] | None = None

    async def models(client: httpx.AsyncClient) -> set[str]:
        response = await client.get(OLLAMA + "/api/tags")
        return {m["name"] for m in response.raise_for_status().json()["models"]}

    async def inspect(item: Json) -> str:
        nonlocal tags
        conn = item["connection"]
        async with gate, httpx.AsyncClient(timeout=5, trust_env=False) as client:
            if item["adapter_type"] == "http_custom":
                endpoint = conn["endpoints"].get("health")
                if not endpoint or endpoint["method"] != "GET":
                    return "unsupported"
                item["default_params"]["timeout_sec"] = 5
                await HTTPAdapter(item, client).health()
                return "online"
            arm = conn["arm"]
            if arm in ("mem0", "memobase"):
                await asyncio.to_thread(service_health, arm)
                return "online"
            profile = conn.get("retrieval", {})
            embedding = profile.get("embedding", "off")
            required = set()
            if embedding == "qwen3-onnx":
                if any(find_spec(x) is None for x in ("onnxruntime", "tokenizers", "numpy")):
                    return "missing_runtime"
                if not all((ROOT / x).is_file() for x in ("tokenizer.json", "model_int8.onnx")):
                    return "missing_model"
            elif embedding != "off":
                required.add(model_tag(embedding))
            if (
                any(
                    profile.get(k, "off") != "off"
                    for k in ("semantic_conditions", "adaptive_schema", "domain_revision")
                )
                or profile.get("reranker", "off") != "off"
                or profile.get("extraction")
                in (
                    "llm",
                    "cascade",
                )
            ):
                required.add(CHAT)
            if required:
                if tags is None:
                    tags = asyncio.create_task(models(client_for_tags))
                if not required.issubset(await tags):
                    return "missing_model"
            return "local"

    async def safe(item: Json) -> str:
        try:
            return await inspect(item)
        except (httpx.TimeoutException, TimeoutError):
            return "timeout"
        except (ExternalBackendError, ConsoleError, httpx.HTTPError) as exc:
            msg = str(exc)
            if "credential" in msg or "环境变量" in msg or "部署配置" in msg:
                return "credential"
            if "401" in msg or "403" in msg:
                return "denied"
            return "timeout" if "Timeout" in msg else "offline"
        except (KeyError, TypeError, ValueError, OSError):
            return "invalid"

    async with httpx.AsyncClient(timeout=5, trust_env=False) as client_for_tags:
        values = await asyncio.gather(*(safe(item) for item in items))
    return {item["id"]: value for item, value in zip(items, values, strict=True)}
