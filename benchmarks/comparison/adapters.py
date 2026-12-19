"""本地记忆及自定义 HTTP 的统一异步协议。"""

from __future__ import annotations

import asyncio
import os
from abc import ABC, abstractmethod
from typing import Any
from urllib.parse import quote

import httpx

from dmsa.console.comparison.config import ENV, SERVICE_ARMS, VARIABLE, clean
from dmsa.console.comparison.datasets import extract
from dmsa.console.comparison.store import Json, encode
from dmsa.errors import ConsoleError
from dmsa.memory import CodingMemory, SearchPolicy, SourceMessage


class BaseMemoryAdapter(ABC):
    """单题拥有独立适配器，原始响应只供脱敏试跑。"""

    raw: Any = None
    secrets: tuple[str, ...] = ()

    @abstractmethod
    async def health(self) -> bool:
        """检查服务可达性。"""

    @abstractmethod
    async def reset(self, namespace: str) -> None:
        """清理题目数据。"""

    @abstractmethod
    async def ingest(self, namespace: str, turns: list[Any], meta: Json) -> None:
        """仅写入历史，不包含参考答案。"""

    @abstractmethod
    async def search(self, namespace: str, query: str, params: Json) -> list[str]:
        """返回检索到的记忆。"""


def render(template: Any, context: Json) -> Any:
    """整值替换保持原类型，字符串插值永不执行表达式。"""
    if isinstance(template, dict):
        return {k: render(v, context) for k, v in template.items()}
    if isinstance(template, list):
        return [render(x, context) for x in template]
    if not isinstance(template, str):
        return template

    def lookup(key: str) -> Any:
        value: Any = context
        for part in key.split("."):
            if not isinstance(value, dict) or part not in value:
                raise ConsoleError("unknown template variable")
            value = value[part]
        return value

    match = VARIABLE.fullmatch(template)
    if match:
        return lookup(match[1])
    return VARIABLE.sub(lambda m: str(lookup(m[1])), template)


class HTTPAdapter(BaseMemoryAdapter):
    """固定来源，不跟随跳转、不将请求正文写入日志。"""

    def __init__(self, config: Json, client: httpx.AsyncClient) -> None:
        """在子进程内解析环境变量，不修改快照。"""
        self.client = client
        self.conn = config["connection"]
        self.mapping = config["payload_mapping"]
        self.params = {"top_k": 5, **config["default_params"]}
        self.headers: dict[str, str] = {}
        for k, v in self.conn["headers"].items():
            match = ENV.fullmatch(v)
            if match:
                secret = os.environ.get(match[1])
                if not secret:
                    raise ConsoleError("missing credential")
                self.secrets += (secret,)
                v = ("Bearer " if v.startswith("Bearer ") else "") + secret
            self.headers[k] = v

    async def _call(self, action: str, namespace: str = "", **variables: Any) -> Any:
        endpoint = self.conn["endpoints"][action]
        path = endpoint["path"].replace("{{namespace}}", quote(namespace, safe=""))
        defaults = {"namespace": "{{namespace}}"}
        if action == "ingest":
            defaults["turns"] = "{{turns}}"
        if action == "search":
            defaults.update(query="{{query}}", top_k="{{params.top_k}}")
        data = render(
            self.mapping.get(action + "_body", defaults),
            {"params": self.params, "namespace": namespace, **variables},
        )
        method = endpoint["method"]
        kwargs: Json = {}
        if action != "health":
            kwargs["params" if method == "GET" else "json"] = data
        self.raw = None
        response = await self.client.request(
            method,
            self.conn["base_url"] + path,
            headers=self.headers,
            timeout=self.params.get("timeout_sec", 30),
            **kwargs,
        )
        response.raise_for_status()
        if response.content:
            try:
                self.raw = clean(response.json(), self.secrets)
            except ValueError:
                self.raw = clean(response.text, self.secrets)
        return self.raw

    async def health(self) -> bool:
        """有健康端点时探测，否则由试跑验证。"""
        if "health" in self.conn["endpoints"]:
            await self._call("health")
        return True

    async def ingest(self, namespace: str, turns: list[Any], meta: Json) -> None:
        """发送历史。"""
        await self._call("ingest", namespace, turns=turns, messages=turns, meta=meta)

    async def search(self, namespace: str, query: str, params: Json) -> list[str]:
        """提取文本列表，拒绝把格式错误当成零分。"""
        body = await self._call("search", namespace, query=query, params=params)
        path = self.mapping.get("search_response_path", "$.memories")
        result = extract(body, path)
        if isinstance(result, str):
            result = [result]
        if not isinstance(result, list) or not all(isinstance(s, str) for s in result):
            raise ConsoleError("invalid memory response")
        return result

    async def reset(self, namespace: str) -> None:
        """仅删除本题数据。"""
        await self._call("reset", namespace)


class LocalAdapter(BaseMemoryAdapter):
    """复用 coding 基准的 CodingMemory、无记忆和稀疏检索策略。"""

    def __init__(self, arm: str) -> None:
        """每题独立数据库，不打开用户记忆库。"""
        self.arm = arm
        self.memory = CodingMemory(":memory:")

    async def health(self) -> bool:
        """本地构造成功即可用。"""
        return True

    async def ingest(self, namespace: str, turns: list[Any], meta: Json) -> None:
        """兼容字符串和 role/content 消息。"""
        messages = []
        for t in turns:
            if isinstance(t, dict):
                message = SourceMessage(
                    str(t.get("role", "user")), str(t.get("content", t.get("text", encode(t))))
                )
            else:
                message = SourceMessage("user", str(t))
            messages.append(message)
        if messages and self.arm != "no_memory":
            self.memory.add("case", namespace, "session", messages)
        self.raw = {"count": len(messages) if self.arm != "no_memory" else 0}

    async def search(self, namespace: str, query: str, params: Json) -> list[str]:
        """稀疏臂关闭向量和经验权重。"""
        policy = SearchPolicy(dense_weight=0, experience_weight=0) if self.arm == "sparse" else None
        hits = (
            []
            if self.arm == "no_memory"
            else self.memory.search(query, namespace, params["top_k"], policy)
        )
        # 元数据前缀会把本地臂独有的请求编号等混入 F1。
        result = [
            h.content.split("]\n", 1)[-1] if h.content.startswith("[request=") else h.content
            for h in hits
        ]
        self.raw = {"memories": result}
        return result

    async def reset(self, namespace: str) -> None:
        """释放本题内存库。"""
        self.memory.close()
        self.raw = None


class ServiceAdapter(BaseMemoryAdapter):
    """复用差旅评测的本机服务，按题隔离数据。"""

    def __init__(self, arm: str, timeout: int) -> None:
        """使用固定的本机端点和进程环境中的凭据。"""
        from benchmarks.vertical.external_backends import build_backend

        self.backend = build_backend(arm, timeout=timeout)

    async def health(self) -> bool:
        """检查本机服务。"""
        await asyncio.to_thread(self.backend.health)
        return True

    async def ingest(self, namespace: str, turns: list[Any], meta: Json) -> None:
        """只传入角色与消息正文。"""
        messages = [
            {
                "role": str(t.get("role", "user")),
                "content": str(t.get("content", t.get("text", ""))),
            }
            if isinstance(t, dict)
            else {"role": "user", "content": str(t)}
            for t in turns
        ]
        await asyncio.to_thread(self.backend.add_session, namespace, messages, session_id=namespace)
        self.raw = {"count": len(messages)}

    async def search(self, namespace: str, query: str, params: Json) -> list[str]:
        """返回服务实际检索的文本，空结果保持为空。"""
        hits = await asyncio.to_thread(self.backend.search, namespace, query, params["top_k"])
        return [hit.content for hit in hits]

    async def reset(self, namespace: str) -> None:
        """只清理本题数据。"""
        await asyncio.to_thread(self.backend.reset, namespace)


def adapter(config: Json, client: httpx.AsyncClient) -> BaseMemoryAdapter:
    """只选择两个已注册类型。"""
    if config["adapter_type"] == "local_python":
        arm = config["connection"]["arm"]
        if arm in SERVICE_ARMS:
            return ServiceAdapter(arm, config["default_params"].get("timeout_sec", 300))
        if "retrieval" in config["connection"]:
            from benchmarks.comparison.retrieval import RetrievalAdapter

            return RetrievalAdapter(config, client)
        return LocalAdapter(arm)
    return HTTPAdapter(config, client)
