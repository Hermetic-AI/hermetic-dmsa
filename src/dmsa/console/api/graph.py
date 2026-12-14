"""关系子图接口（只读）：锚点、工程关系与血缘的有界视图。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends

from dmsa.console.app_state import AppState
from dmsa.console.services import graph_service


def build_router(state: AppState) -> APIRouter:
    """构造关系子图路由。"""
    router = APIRouter(tags=["graph"], dependencies=[Depends(state.security.read)])

    @router.get("/graph")
    def get_graph(
        scope: str = "", root: str = "", depth: int = 1, limit: int = 120
    ) -> dict[str, Any]:
        """返回有界子图：节点、边、截断标记与计数。

        ``scope`` 为空表示全库；``root`` 指定起点切片；``depth`` 为 1 到 3 的扩展
        跳数；``limit`` 与服务层硬上限共同约束节点规模。
        """
        return graph_service.subgraph(
            state.database, scope=scope, root=root, depth=depth, limit=limit
        )

    return router
