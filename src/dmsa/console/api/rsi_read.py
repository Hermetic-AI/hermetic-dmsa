"""RSI 只读接口：策略、事件、轨迹、诊断与任务结果。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends

from dmsa.console.app_state import AppState
from dmsa.console.serializers import jsonable
from dmsa.console.services import rsi_service


def _json(value: Any) -> dict[str, Any]:
    """把服务层结果规范成 JSON 友好的字典。"""
    payload: dict[str, Any] = jsonable(value)
    return payload


def build_router(state: AppState) -> APIRouter:
    """构造 RSI 只读路由。"""
    router = APIRouter(tags=["rsi"], dependencies=[Depends(state.security.read)])

    @router.get("/rsi/policy")
    def get_policy(scope: str = "") -> dict[str, Any]:
        """返回 scope 的活动策略、版本与来源。"""
        return _json(rsi_service.policy_state(state.database, scope))

    @router.get("/rsi/events")
    def get_events(scope: str = "", limit: int = 100) -> dict[str, Any]:
        """返回审计事件；``scope`` 为空时列出全部 scope。"""
        return _json(rsi_service.events(state.database, scope, limit))

    @router.get("/rsi/traces")
    def get_traces(
        scope: str = "",
        labeled: str = "",
        page: str | None = None,
        page_size: str | None = None,
        limit: int | None = None,
    ) -> dict[str, Any]:
        """服务端分页返回检索轨迹与标签状态；默认每页 40 条，上限 200 条。

        ``labeled`` 可取 ``''``/``1``/``0``/``true``/``false``；``limit`` 仅作向后
        兼容：未给出 ``page_size`` 时等价于 ``page_size=limit``。
        """
        return _json(
            rsi_service.traces(
                state.database,
                scope,
                labeled=labeled,
                page=page,
                page_size=page_size,
                limit=limit,
            )
        )

    @router.get("/rsi/traces/{trace_id}")
    def get_trace(trace_id: str, scope: str = "") -> dict[str, Any]:
        """返回单条轨迹的命中证据预览、标签与任务结果。"""
        return _json(rsi_service.trace_detail(state.database, scope, trace_id))

    @router.get("/rsi/diagnostics")
    def get_diagnostics(scope: str = "") -> dict[str, Any]:
        """返回 scope 内达到提案门槛的失败诊断。"""
        return _json(rsi_service.diagnostics(state.database, scope))

    @router.get("/rsi/task-results")
    def get_task_results(scope: str = "") -> dict[str, Any]:
        """返回 scope 内如实上报的任务结果与成功失败计数。"""
        return _json(rsi_service.task_results(state.database, scope))

    return router
