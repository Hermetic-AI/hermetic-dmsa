"""训练工作台沙箱接口：只读回放候选策略，绝不激活。

沙箱与真实进化共用同一套回放与门禁实现，但不写 ``rsi_active``、不注册候选、
不调用模型，因此挂在只读能力下即可使用。
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends

from dmsa.console.app_state import AppState
from dmsa.console.serializers import jsonable
from dmsa.console.services.policy_sandbox import DEFAULT_TOP_K, run_sandbox
from dmsa.errors import ConsoleError
from dmsa.gradient.feedback import RetrievalFeedbackStore

JsonBody = Annotated[dict[str, Any], Body()]


def _json(value: Any) -> dict[str, Any]:
    """把服务层结果规范成 JSON 友好的字典。"""
    payload: dict[str, Any] = jsonable(value)
    return payload


def build_router(state: AppState) -> APIRouter:
    """构造训练沙箱路由。"""
    router = APIRouter(tags=["training"], dependencies=[Depends(state.security.read)])

    @router.post("/training/sandbox")
    def post_sandbox(body: JsonBody) -> dict[str, Any]:
        """回放候选策略并返回门禁结论；不激活、不写 ``rsi_active``。"""
        if not isinstance(body, dict):
            raise ConsoleError("request body must be an object")
        store = RetrievalFeedbackStore(state.database)
        try:
            return _json(
                run_sandbox(
                    state.memory(),
                    store,
                    body.get("policy_overrides"),
                    scope=body.get("scope", ""),
                    top_k=body.get("top_k", DEFAULT_TOP_K),
                )
            )
        finally:
            store.close()

    return router
