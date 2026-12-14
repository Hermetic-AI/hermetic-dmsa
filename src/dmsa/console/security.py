"""认证与能力门禁：读 / 写 / 任务 / 模型四级依赖。

默认只读；写操作、后台任务与模型调用分别由独立开关控制，缺一即 403。
同时校验 ``Origin``，避免本机其他网页借浏览器向控制台发跨站请求。
"""

from __future__ import annotations

import secrets

from fastapi import HTTPException, Request

from dmsa.console.settings import ConsoleSettings
from dmsa.observability import get_logger

_logger = get_logger("dmsa.console.security")

_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


class ConsoleSecurity:
    """把设置转换成 FastAPI 依赖。"""

    def __init__(self, settings: ConsoleSettings) -> None:
        """保存设置，供各依赖判断能力开关。"""
        self._settings = settings

    def read(self, request: Request) -> None:
        """只读接口：校验令牌与跨站来源。"""
        self._authenticate(request)

    def write(self, request: Request) -> None:
        """写接口：需要 ``--allow-writes``。"""
        self._authenticate(request)
        self._require(request, "writes", self._settings.allow_writes)

    def job(self, request: Request) -> None:
        """任务接口：需要 ``--allow-jobs``。"""
        self._authenticate(request)
        self._require(request, "jobs", self._settings.allow_jobs)

    def model(self, request: Request) -> None:
        """模型辅助接口：需要 ``--allow-models``。"""
        self._authenticate(request)
        self._require(request, "models", self._settings.allow_models)

    def _authenticate(self, request: Request) -> None:
        """校验 bearer/x-api-key 令牌与同源来源。"""
        expected = self._settings.token
        if expected:
            supplied = request.headers.get("x-api-key", "")
            authorization = request.headers.get("authorization", "")
            if authorization:
                parts = authorization.split(" ", 1)
                if len(parts) == 2 and parts[0].lower() in {"bearer", "token"}:
                    supplied = parts[1]
            if not supplied or not secrets.compare_digest(
                supplied.encode("utf-8"), expected.encode("utf-8")
            ):
                _logger.warning(
                    "unauthorized console request",
                    path=request.url.path,
                    reason="missing" if not supplied else "mismatch",
                )
                raise HTTPException(
                    status_code=401,
                    detail="unauthorized",
                    headers={"WWW-Authenticate": "Bearer"},
                )
        if request.method not in _SAFE_METHODS:
            self._check_origin(request)

    @staticmethod
    def _check_origin(request: Request) -> None:
        """拒绝来自其他站点的写请求。"""
        origin = request.headers.get("origin")
        if not origin:
            return
        host = request.headers.get("host", "")
        if origin.split("://", 1)[-1] != host:
            _logger.warning("cross-origin console request rejected", path=request.url.path)
            raise HTTPException(status_code=403, detail="cross-origin request rejected")

    @staticmethod
    def _require(request: Request, capability: str, enabled: bool) -> None:
        """能力开关关闭时返回 403，并说明如何开启。"""
        if enabled:
            return
        _logger.warning("console capability disabled", capability=capability, path=request.url.path)
        raise HTTPException(
            status_code=403,
            detail=f"capability '{capability}' is disabled; restart with the matching --allow flag",
        )
