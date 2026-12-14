"""记忆切片列表与单条详情接口（只读）。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request

from dmsa.console.app_state import AppState
from dmsa.console.services import memory_service


def _multi_query(request: Request) -> dict[str, list[str]]:
    """把查询串还原成 ``read_records`` 期望的多值字典。"""
    query: dict[str, list[str]] = {}
    for key, value in request.query_params.multi_items():
        query.setdefault(key, []).append(value)
    return query


def build_router(state: AppState) -> APIRouter:
    """构造记忆浏览路由。"""
    router = APIRouter(tags=["memories"], dependencies=[Depends(state.security.read)])

    @router.get("/memories")
    def list_memories(request: Request) -> dict[str, Any]:
        """分页筛选记忆切片；``all=1`` 时返回全量（受扫描上限保护）。"""
        return memory_service.records(state.database, _multi_query(request))

    @router.get("/memories/{chunk_id}")
    def get_memory(chunk_id: str) -> dict[str, Any]:
        """返回单条切片的 provenance、证据字段、血缘与邻居。"""
        return memory_service.chunk_detail(state.database, chunk_id)

    return router
