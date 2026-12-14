"""概览、时间线、facets 与能力开关接口（只读）。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends

from dmsa.console.app_state import AppState
from dmsa.console.services import memory_service


def build_router(state: AppState) -> APIRouter:
    """构造概览路由。"""
    router = APIRouter(tags=["overview"], dependencies=[Depends(state.security.read)])

    @router.get("/overview")
    def get_overview() -> dict[str, Any]:
        """返回库级计数、可选表、冲突、语料与向量覆盖。"""
        return memory_service.overview(state.database)

    @router.get("/timeline")
    def get_timeline(bucket: str = "day", scope: str = "") -> dict[str, Any]:
        """按天/周/月返回切片、请求与会话数量。"""
        points = memory_service.timeline(state.database, bucket, scope)
        return {"bucket": bucket, "scope": scope, "points": points}

    @router.get("/facets")
    def get_facets(limit: int = 40) -> dict[str, Any]:
        """返回筛选候选值（scope、角色、结果、符号、路径）。"""
        return memory_service.facets(state.database, limit)

    @router.get("/capabilities")
    def get_capabilities() -> dict[str, bool]:
        """返回能力开关，前端据此决定是否渲染写操作入口。"""
        return state.settings.capabilities()

    return router
