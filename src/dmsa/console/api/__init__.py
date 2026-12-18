"""控制台路由注册表。

每个模块暴露 ``build_router(state)``，由这里统一挂到 ``/api`` 前缀下；
新增板块只需在这里追加一行。
"""

from __future__ import annotations

from fastapi import FastAPI

from dmsa.console.api import (
    audit,
    comparison,
    dataset_builder,
    datasets_preview,
    datasets_registry,
    eval_compare,
    eval_detail,
    eval_index,
    eval_jobs,
    governance_read,
    governance_write,
    graph,
    memories,
    overview,
    rsi_read,
    rsi_write,
    search_advanced,
    search_basic,
    training_labeling,
    training_sandbox,
)
from dmsa.console.app_state import AppState

_MODULES = (
    overview,
    memories,
    search_basic,
    search_advanced,
    graph,
    governance_read,
    governance_write,
    eval_index,
    eval_detail,
    eval_compare,
    eval_jobs,
    rsi_read,
    rsi_write,
    training_labeling,
    training_sandbox,
    datasets_registry,
    datasets_preview,
    comparison,
    dataset_builder,
    audit,
)


def register_routers(app: FastAPI, state: AppState) -> None:
    """注册全部 API 路由。"""
    for module in _MODULES:
        app.include_router(module.build_router(state), prefix="/api")
