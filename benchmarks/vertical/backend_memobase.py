"""Memobase 后端的评测适配（原生 HTTP，不依赖官方 SDK）。

为什么不用 SDK：评测中枢只依赖标准库 + requests，SDK 会把 httpx/pydantic 版本
锁进 benchmarks 的运行环境；原生 HTTP 让"后端不可用"能被干净地记成 ``skipped``。

写入沿用同步语义：``insert(wait_process=true)`` + ``flush(wait_process=true)``，
保证写完立刻可检索。取回沿用"profile + event"两条来源并按 profile 优先截断，
与 fh-travel 侧适配器口径一致——已知这会让同一事实出现两次，属于后端行为，
报告里按原样计入，不做去重美化。
"""

from __future__ import annotations

import os
import uuid
from pathlib import Path
from typing import Any

import requests

from benchmarks.vertical.external_backends import (
    DEFAULT_TIMEOUT,
    DEFAULT_URLS,
    ExternalBackendError,
    ExternalHit,
)

#: 鉴权令牌环境变量；缺失时该臂记 ``skipped``，不写 0。
TOKEN_ENV = "MEMOBASE_API_KEY"


def _local_token() -> str:
    """仅为固定本机端点读取部署令牌，不将其导入共享进程环境。"""
    pointer = Path.home() / ".dmsa" / "memobase-env-path"
    if not pointer.is_file():
        return ""
    try:
        source = Path(pointer.read_text(encoding="utf-8-sig").strip())
        if not source.is_absolute():
            raise ExternalBackendError("Memobase 部署配置需要绝对路径")
        with source.open(encoding="utf-8-sig") as stream:
            for line in stream:
                key, sep, value = line.partition("=")
                if sep and key.strip() == "MEMOBASE_ACCESS_TOKEN":
                    return value.strip().strip("'").strip('"')
    except (OSError, UnicodeError) as exc:
        raise ExternalBackendError("Memobase 本机部署配置不可读") from exc
    return ""


API_PREFIX = "/api/v1"
_PROFILE_MAX_TOKENS = 100_000
_EVENT_SIMILARITY = 0.2
_EVENT_DAYS = 180


class MemobaseBackend:
    """Memobase 原生 HTTP 后端。"""

    name = "memobase"

    def __init__(
        self,
        base_url: str,
        *,
        timeout: float = DEFAULT_TIMEOUT,
        session: Any = None,
        token_env: str = TOKEN_ENV,
    ) -> None:
        """绑定地址、超时与令牌环境变量；令牌缺失直接判定不可用。"""
        if not base_url:
            raise ExternalBackendError("Memobase 缺少 base_url")
        token = os.environ.get(token_env)
        local = base_url.rstrip("/") == DEFAULT_URLS["memobase"]
        if not token and token_env == TOKEN_ENV and local:
            token = _local_token()
        if not token:
            raise ExternalBackendError(f"Memobase 缺少环境变量 {token_env}")
        self.base_url = base_url.rstrip("/") + API_PREFIX
        self.timeout = timeout
        self._token = token
        self._session = session if session is not None else requests.Session()

    @staticmethod
    def user_id_for(scope: str) -> str:
        """把评测 scope 映射成稳定的 UUID5 用户 ID。"""
        return str(uuid.uuid5(uuid.NAMESPACE_URL, f"dmsa-eval:memobase:{scope}"))

    def health(self) -> None:
        """只读探活。"""
        self._request("GET", "/healthcheck")

    def reset(self, scope: str) -> None:
        """删除该 scope 对应的用户；不存在视为成功。"""
        self._request("DELETE", f"/users/{self.user_id_for(scope)}", allow_not_found=True)

    def add_session(
        self,
        scope: str,
        messages: list[dict[str, str]],
        *,
        session_id: str = "",
        date: str = "",
    ) -> None:
        """同步写入一段会话并立即 flush。"""
        if not messages:
            return
        user_id = self.user_id_for(scope)
        self._ensure_user(user_id)
        body = {
            "blob_type": "chat",
            "fields": {"session_id": session_id, "source_date": date},
            "blob_data": {
                "messages": [
                    {"role": str(item.get("role", "user")), "content": str(item.get("content", ""))}
                    for item in messages
                ]
            },
        }
        self._request(
            "POST", f"/blobs/insert/{user_id}", params={"wait_process": "true"}, json_body=body
        )
        self._request("POST", f"/users/buffer/{user_id}/chat", params={"wait_process": "true"})

    def search(self, scope: str, query: str, top_k: int) -> list[ExternalHit]:
        """取回 profile + event 证据，profile 优先，按 ``top_k`` 截断。"""
        if top_k <= 0:
            return []
        user_id = self.user_id_for(scope)
        if not self._user_exists(user_id):
            return []
        hits = self._profiles(user_id)
        if str(query).strip():
            hits.extend(self._events(user_id, query, top_k))
        return hits[:top_k]

    def close(self) -> None:
        """关闭底层连接。"""
        close = getattr(self._session, "close", None)
        if callable(close):
            close()

    def _ensure_user(self, user_id: str) -> None:
        """用户不存在时创建。"""
        if self._user_exists(user_id):
            return
        self._request("POST", "/users", json_body={"data": None, "id": user_id})

    def _user_exists(self, user_id: str) -> bool:
        """判断用户是否存在。"""
        try:
            self._request("GET", f"/users/{user_id}")
        except ExternalBackendError as exc:
            if "404" in str(exc):
                return False
            raise
        return True

    def _profiles(self, user_id: str) -> list[ExternalHit]:
        """读取 profile 列表。"""
        data = self._request(
            "GET", f"/users/profile/{user_id}", params={"max_token_size": _PROFILE_MAX_TOKENS}
        )
        items = data.get("profiles") if isinstance(data, dict) else None
        return _content_hits(items, "profile")

    def _events(self, user_id: str, query: str, top_k: int) -> list[ExternalHit]:
        """按问题检索 event，并展开其中的 profile_delta。"""
        data = self._request(
            "GET",
            f"/users/event/search/{user_id}",
            params={
                "query": query,
                "topk": top_k,
                "similarity_threshold": _EVENT_SIMILARITY,
                "time_range_in_days": _EVENT_DAYS,
            },
        )
        events = data.get("events") if isinstance(data, dict) else None
        hits: list[ExternalHit] = []
        for index, event in enumerate(events if isinstance(events, list) else []):
            if not isinstance(event, dict):
                continue
            event_id = str(event.get("id") or f"event-{index}")
            deltas = ((event.get("event_data") or {}).get("profile_delta")) or []
            for position, delta in enumerate(deltas if isinstance(deltas, list) else []):
                content = delta.get("content") if isinstance(delta, dict) else None
                if isinstance(content, str) and content.strip():
                    hits.append(ExternalHit(id=f"{event_id}:{position}", content=content))
        return hits

    def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        allow_not_found: bool = False,
    ) -> Any:
        """发一次请求并解开 ``{errno, errmsg, data}`` 信封。"""
        try:
            response = self._session.request(
                method,
                f"{self.base_url}{path}",
                params=params,
                json=json_body,
                headers={"Authorization": f"Bearer {self._token}", "Accept": "application/json"},
                timeout=self.timeout,
            )
        except requests.RequestException as exc:
            raise ExternalBackendError(
                f"Memobase 网络错误：{method} {path}（{type(exc).__name__}）"
            ) from exc
        if response.status_code == 404:
            if allow_not_found:
                return {}
            raise ExternalBackendError(f"Memobase HTTP 404：{method} {path}")
        if response.status_code >= 400:
            raise ExternalBackendError(f"Memobase HTTP {response.status_code}：{method} {path}")
        try:
            body = response.json() if response.content else {}
        except ValueError as exc:
            raise ExternalBackendError(f"Memobase 返回了非 JSON 响应：{method} {path}") from exc
        errno = body.get("errno") if isinstance(body, dict) else None
        if errno not in (0, None):
            if allow_not_found and errno == 404:
                return {}
            message = str(body.get("errmsg") or "")[:200]
            raise ExternalBackendError(f"Memobase errno={errno}：{method} {path}（{message}）")
        return body.get("data") if isinstance(body, dict) else {}


def _content_hits(items: Any, prefix: str) -> list[ExternalHit]:
    """把带 ``content`` 字段的条目转成命中。"""
    hits: list[ExternalHit] = []
    for index, item in enumerate(items if isinstance(items, list) else []):
        if not isinstance(item, dict):
            continue
        content = item.get("content")
        if isinstance(content, str) and content.strip():
            hits.append(ExternalHit(id=str(item.get("id") or f"{prefix}-{index}"), content=content))
    return hits
