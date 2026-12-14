"""评测运行对比接口（只读）。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends

from dmsa.console.app_state import AppState
from dmsa.console.serializers import jsonable, with_official_badge
from dmsa.errors import ConsoleError

MAX_COMPARE_RUNS = 8


def _parse_ids(raw: str) -> list[str]:
    """解析逗号分隔的 run id 列表，去重并校验数量。"""
    unique = list(dict.fromkeys(item.strip() for item in raw.split(",") if item.strip()))
    if len(unique) < 2:
        raise ConsoleError("compare needs at least two run ids")
    if len(unique) > MAX_COMPARE_RUNS:
        raise ConsoleError(f"compare accepts at most {MAX_COMPARE_RUNS} run ids")
    return unique


def build_router(state: AppState) -> APIRouter:
    """构造评测对比路由。"""
    router = APIRouter(tags=["eval"], dependencies=[Depends(state.security.read)])

    @router.get("/eval/compare")
    def compare(ids: str = "") -> dict[str, Any]:
        """以第一个 run 为基线，返回多个运行的代理指标差分。"""
        body: dict[str, Any] = jsonable(state.results().compare(_parse_ids(ids)))
        return with_official_badge(body)

    return router
