"""Mem0 自托管后端（``/memories`` 与 ``/search``）的评测适配。

只实现评测需要的四个动作：探活、清空、写入一段会话、按问题取回证据。
写入与检索都走同步接口，不做轮询；写入返回体里的记忆条目只用于诊断计数，
判分一律以"取回的证据文本"为准。

已知限制（写进报告而不是掩盖）：Mem0 的 ``/search`` 拒绝空查询，因此空问题
改走列表接口；后端不返回会话映射，``evidence_recall`` 由执行层记 ``None``。
"""

from __future__ import annotations

import os
from typing import Any

import requests

from benchmarks.vertical.external_backends import (
    DEFAULT_TIMEOUT,
    ExternalBackendError,
    ExternalHit,
)

#: 可选鉴权环境变量；本地评测容器默认关闭鉴权，留空即不带鉴权头。
TOKEN_ENV = "MEM0_API_KEY"
_RESULT_KEYS = ("results", "memories")
_TEXT_KEYS = ("memory", "data", "content")


class Mem0Backend:
    """Mem0 自托管 HTTP 后端。"""

    name = "mem0"

    def __init__(
        self,
        base_url: str,
        *,
        timeout: float = DEFAULT_TIMEOUT,
        session: Any = None,
    ) -> None:
        """绑定地址与超时；``session`` 可注入，便于测试。"""
        if not base_url:
            raise ExternalBackendError("Mem0 缺少 base_url")
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self._session = session if session is not None else requests.Session()

    def health(self) -> None:
        """只读探活：不写记忆、不调模型。"""
        self._request("GET", "/memories", params={"user_id": "__dmsa_health__", "top_k": 1})

    def reset(self, scope: str) -> None:
        """删除该 scope 的全部记忆；不存在视为成功。"""
        self._request("DELETE", "/memories", params={"user_id": scope}, allow_not_found=True)

    def add_session(
        self,
        scope: str,
        messages: list[dict[str, str]],
        *,
        session_id: str = "",
        date: str = "",
    ) -> None:
        """把一段会话写入 Mem0（同步抽取）。"""
        if not messages:
            return
        payload = {
            "messages": [
                {"role": str(item.get("role", "user")), "content": str(item.get("content", ""))}
                for item in messages
            ],
            "user_id": scope,
            "metadata": {"session_id": session_id, "date": date},
        }
        self._request("POST", "/memories", json_body=payload)

    def search(self, scope: str, query: str, top_k: int) -> list[ExternalHit]:
        """按问题取回证据；空问题改走列表接口。"""
        if top_k <= 0:
            return []
        if not str(query).strip():
            body = self._request("GET", "/memories", params={"user_id": scope, "top_k": top_k})
        else:
            body = self._request(
                "POST",
                "/search",
                json_body={
                    "query": query,
                    "filters": {"user_id": scope},
                    "top_k": top_k,
                    "show_expired": False,
                },
            )
        return _hits(body)[:top_k]

    def close(self) -> None:
        """关闭底层连接。"""
        close = getattr(self._session, "close", None)
        if callable(close):
            close()

    def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        allow_not_found: bool = False,
    ) -> Any:
        """发一次请求并解析 JSON；失败统一抛 :class:`ExternalBackendError`。"""
        headers = {"Accept": "application/json"}
        token = os.environ.get(TOKEN_ENV)
        if token:
            headers["X-API-Key"] = token
        try:
            response = self._session.request(
                method,
                f"{self.base_url}{path}",
                params=params,
                json=json_body,
                headers=headers,
                timeout=self.timeout,
            )
        except requests.RequestException as exc:
            raise ExternalBackendError(
                f"Mem0 网络错误：{method} {path}（{type(exc).__name__}）"
            ) from exc
        if allow_not_found and response.status_code == 404:
            return {}
        if response.status_code >= 400:
            raise ExternalBackendError(f"Mem0 HTTP {response.status_code}：{method} {path}")
        try:
            return response.json() if response.content else {}
        except ValueError as exc:
            raise ExternalBackendError(f"Mem0 返回了非 JSON 响应：{method} {path}") from exc


def _hits(body: Any) -> list[ExternalHit]:
    """从响应体里取出命中列表，兼容 ``results`` / ``memories`` 与裸列表。"""
    items: Any = body
    if isinstance(body, dict):
        for key in _RESULT_KEYS:
            if isinstance(body.get(key), list):
                items = body[key]
                break
        else:
            items = []
    if not isinstance(items, list):
        return []
    hits: list[ExternalHit] = []
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            continue
        text = ""
        for key in _TEXT_KEYS:
            value = item.get(key)
            if isinstance(value, str) and value.strip():
                text = value
                break
        if not text:
            continue
        score = item.get("score")
        hits.append(
            ExternalHit(
                id=str(item.get("id") or f"mem0-{index}"),
                content=text,
                score=float(score) if isinstance(score, (int, float)) else None,
            )
        )
    return hits
