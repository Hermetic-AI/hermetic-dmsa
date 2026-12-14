"""控制台审计流水只读接口：按动作、作用域与状态码过滤的分页查询。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends

from dmsa.console.app_state import AppState
from dmsa.console.pagination import parse_page
from dmsa.console.services.console_audit import AUDIT_FILE, AuditFilters, ConsoleAuditStore
from dmsa.errors import ConsoleError


def _status_filter(raw: str) -> int | None:
    """把 ``status`` 查询参数解析成整数；空串表示不过滤。"""
    text = str(raw).strip()
    if not text:
        return None
    try:
        return int(text)
    except ValueError as exc:
        raise ConsoleError("status must be an integer") from exc


def build_router(state: AppState) -> APIRouter:
    """构造审计流水路由；读能力即可访问，审计库不可用时返回 ``available: false``。"""
    store = ConsoleAuditStore(state.settings.jobs_root / AUDIT_FILE)
    router = APIRouter(tags=["audit"], dependencies=[Depends(state.security.read)])

    @router.get("/audit")
    def list_audit(
        page: str | None = None,
        page_size: str | None = None,
        action: str = "",
        scope: str = "",
        status: str = "",
    ) -> dict[str, Any]:
        """分页返回审计流水（最新在前）；默认每页 40 条，上限 200 条。"""
        params = parse_page(page, page_size)
        filters = AuditFilters(
            action=action.strip(), scope=scope.strip(), status=_status_filter(status)
        )
        return store.page(filters, params)

    return router
