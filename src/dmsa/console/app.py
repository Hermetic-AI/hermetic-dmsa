"""控制台 FastAPI 应用装配：状态、异常映射、路由、审计中间件与静态前端。"""

from __future__ import annotations

import sqlite3
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any
from urllib.parse import parse_qs

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from starlette.datastructures import Headers
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from dmsa.console.api import register_routers
from dmsa.console.app_state import AppState
from dmsa.console.services.console_audit import (
    AUDIT_FILE,
    MAX_BODY_BYTES,
    MUTATING_METHODS,
    ConsoleAuditStore,
    derive_action,
    derive_actor,
    extract_detail,
    extract_scope,
)
from dmsa.console.settings import ConsoleSettings
from dmsa.console.static import mount_static
from dmsa.errors import ConsoleError, ConsoleForbiddenError, ConsoleJobError, DMSAError
from dmsa.memory import CodingMemoryConflictError, CodingMemoryValidationError
from dmsa.observability import get_logger

_logger = get_logger("dmsa.console.app")

#: 错误响应体的缓冲上限：只为审计取 ``detail``，超出部分不再保留。
MAX_DETAIL_BYTES = 4 * 1024


def _console_status(exc: ConsoleError) -> int:
    """把控制台错误映射成 HTTP 状态码。"""
    if isinstance(exc, ConsoleForbiddenError):
        return 403
    if isinstance(exc, ConsoleJobError):
        return 503
    return 400


def _install_error_handlers(app: FastAPI) -> None:
    """注册不泄露内部细节的错误处理器。"""

    @app.exception_handler(ConsoleError)
    async def console_error(request: Request, exc: ConsoleError) -> JSONResponse:
        """控制台自身错误：返回可读原因与对应状态码。"""
        return JSONResponse(
            status_code=_console_status(exc),
            content={"detail": exc.message, "code": exc.code.value},
        )

    @app.exception_handler(CodingMemoryValidationError)
    async def validation_error(request: Request, exc: CodingMemoryValidationError) -> JSONResponse:
        """记忆层入参校验失败。"""
        return JSONResponse(status_code=422, content={"detail": exc.message})

    @app.exception_handler(CodingMemoryConflictError)
    async def conflict_error(request: Request, exc: CodingMemoryConflictError) -> JSONResponse:
        """幂等键冲突。"""
        return JSONResponse(status_code=409, content={"detail": exc.message})

    @app.exception_handler(DMSAError)
    async def dmsa_error(request: Request, exc: DMSAError) -> JSONResponse:
        """其他库内错误：只回显错误码，不回显内部消息。"""
        _logger.error(
            "console operation failed",
            path=request.url.path,
            code=exc.code.value,
            error_type=type(exc).__name__,
        )
        return JSONResponse(status_code=503, content={"detail": "operation failed"})

    @app.exception_handler(sqlite3.Error)
    async def database_error(request: Request, exc: sqlite3.Error) -> JSONResponse:
        """数据库故障返回固定响应。"""
        _logger.error(
            "console database error",
            path=request.url.path,
            error_type=type(exc).__name__,
        )
        return JSONResponse(status_code=503, content={"detail": "database unavailable"})


@dataclass(frozen=True)
class _AuditRequest:
    """一次变更请求的审计上下文。"""

    actor: str
    action: str
    method: str
    path: str
    scope: str


async def _capture_body(receive: Receive, captured: list[Message]) -> bool:
    """缓冲请求体消息并返回是否在上限内完整捕获。

    超过上限后立即停止捕获：剩余字节留在原始流里继续流式转发，已缓冲的消息
    由 :func:`_replay` 按顺序回放，因此大请求体与流式上传都不会被截断。
    """
    size = 0
    while True:
        message = await receive()
        captured.append(message)
        if message["type"] != "http.request":
            return True
        size += len(message.get("body", b""))
        if size > MAX_BODY_BYTES:
            return False
        if not message.get("more_body", False):
            return True


def _replay(receive: Receive, captured: list[Message]) -> Receive:
    """把已缓冲的消息按顺序回放给下游，之后继续转发原始 receive。"""
    pending = list(captured)

    async def wrapped() -> Message:
        """先回放缓冲消息，再透传原始流。"""
        if pending:
            return pending.pop(0)
        return await receive()

    return wrapped


def _query_scope(scope: Scope) -> str:
    """从原始查询串里取出 ``scope``。"""
    raw = scope.get("query_string", b"")
    values = parse_qs(raw.decode("latin-1")).get("scope", [])
    return values[0] if values else ""


class AuditMiddleware:
    """把 ``/api`` 下的变更请求（含被拒绝与失败的）写入持久审计流水。"""

    def __init__(self, app: ASGIApp, store: ConsoleAuditStore) -> None:
        """保存下游应用与审计存储。"""
        self._app = app
        self._store = store

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """只审计 ``/api`` 下的变更方法，其余请求原样透传。"""
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        method = str(scope.get("method", "GET")).upper()
        path = str(scope.get("path", ""))
        if method not in MUTATING_METHODS or not path.startswith("/api/"):
            await self._app(scope, receive, send)
            return
        await self._audit(scope, method, path, receive, send)

    async def _audit(
        self, scope: Scope, method: str, path: str, receive: Receive, send: Send
    ) -> None:
        """缓冲请求体、观测响应状态并落一行审计记录。"""
        started = time.perf_counter()
        headers = Headers(scope=scope)
        captured: list[Message] = []
        complete = await _capture_body(receive, captured)
        body = b"".join(message.get("body", b"") for message in captured) if complete else b""
        request = _AuditRequest(
            actor=derive_actor(headers.get("authorization", "")),
            action=derive_action(method, path),
            method=method,
            path=path,
            scope=extract_scope(_query_scope(scope), body),
        )
        status = 500
        detail = bytearray()

        async def send_wrapper(message: Message) -> None:
            """透传响应的同时记录状态码与错误原因。"""
            nonlocal status
            if message["type"] == "http.response.start":
                status = int(message["status"])
            elif message["type"] == "http.response.body" and status >= 400:
                room = MAX_DETAIL_BYTES - len(detail)
                if room > 0:
                    detail.extend(message.get("body", b"")[:room])
            await send(message)

        try:
            await self._app(scope, _replay(receive, captured), send_wrapper)
        except Exception as exc:  # 审计必须先落盘，再把异常交给上层
            self._record(request, 500, type(exc).__name__, started)
            raise
        self._record(request, status, extract_detail(bytes(detail)), started)

    def _record(self, request: _AuditRequest, status: int, detail: str, started: float) -> None:
        """落一行审计记录；审计是旁路，任何失败都只记 warning，绝不影响请求。"""
        try:
            self._store.append(
                {
                    "created_at": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
                    "actor": request.actor,
                    "action": request.action,
                    "method": request.method,
                    "path": request.path,
                    "scope": request.scope,
                    "status": status,
                    "ok": 1 if status < 400 else 0,
                    "duration_ms": int((time.perf_counter() - started) * 1000),
                    "detail": detail,
                }
            )
        except Exception as exc:  # 存储层已兜底，这里只防意外类型
            _logger.warning("console audit record failed", error_type=type(exc).__name__)


def create_app(settings: ConsoleSettings) -> FastAPI:
    """创建控制台应用；路由注册完成后才挂载静态目录。"""
    app = FastAPI(title="DMSA Console", docs_url=None, redoc_url=None)
    state = AppState(settings)
    app.state.console = state
    app.state.audit = ConsoleAuditStore(settings.jobs_root / AUDIT_FILE)
    app.add_middleware(AuditMiddleware, store=app.state.audit)
    _install_error_handlers(app)
    register_routers(app, state)
    from dmsa.console.api.gateway import attach

    attach(app, state)

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        """无认证存活探针；附带数据库文件名供前端状态栏展示（不含目录）。"""
        return {
            "ok": True,
            "capabilities": settings.capabilities(),
            "database": settings.database.name,
        }

    # 静态目录必须最后挂载：Mount("/") 会吞掉之后注册的任何路由。
    mount_static(app)
    return app
