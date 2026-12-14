"""评测运行详情与逐任务行分页接口（只读）。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends

from dmsa.console.app_state import AppState
from dmsa.console.pagination import parse_page
from dmsa.console.services import eval_artifact


def build_router(state: AppState) -> APIRouter:
    """构造评测详情路由。"""
    router = APIRouter(tags=["eval"], dependencies=[Depends(state.security.read)])

    @router.get("/eval/runs/{run_id}")
    def get_run(run_id: str) -> dict[str, Any]:
        """返回单个运行的聚合详情，不含逐任务行。"""
        index = state.results()
        summary = index.summary(run_id)
        return eval_artifact.detail(run_id, index.load(run_id), summary)

    @router.get("/eval/runs/{run_id}/rows")
    def get_rows(
        run_id: str,
        page: str | None = None,
        page_size: str | None = None,
        arm: str = "",
        kind: str = "",
        noise: str = "",
        question_type: str = "",
    ) -> dict[str, Any]:
        """服务端分页返回逐任务行；默认每页 40 条，上限 200 条。"""
        params = parse_page(page, page_size)
        return eval_artifact.rows_page_indexed(
            state.results(), run_id, arm, kind, noise, params, question_type
        )

    return router
