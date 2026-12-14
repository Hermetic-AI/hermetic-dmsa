"""训练工作台标注接口：列出标注样本并写入显式标签。"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends

from dmsa.console.app_state import AppState
from dmsa.console.serializers import jsonable
from dmsa.console.services import rsi_service, training_import

JsonBody = Annotated[dict[str, Any], Body()]


def _json(value: Any) -> dict[str, Any]:
    """把服务层结果规范成 JSON 友好的字典。"""
    payload: dict[str, Any] = jsonable(value)
    return payload


def build_router(state: AppState) -> APIRouter:
    """构造训练标注路由。"""
    router = APIRouter(tags=["training"])

    @router.get("/training/cases", dependencies=[Depends(state.security.read)])
    def list_cases(
        scope: str = "", limit: int = 200, page: int = 1, page_size: int = 40
    ) -> dict[str, Any]:
        """SQL 层分页返回 scope 内已标注样本；闭环表缺失时返回空信封。"""
        return _json(rsi_service.cases(state.database, scope, page, page_size, limit))

    @router.post("/training/labels", dependencies=[Depends(state.security.write)])
    def create_label(body: JsonBody) -> dict[str, Any]:
        """写入显式标签；``relevant_ids`` 必须由调用方给出，绝不自动补全。"""
        return _json(rsi_service.record_feedback(state.database, body))

    @router.post("/training/import-eval-case", dependencies=[Depends(state.security.write)])
    def import_eval_case(body: JsonBody) -> dict[str, Any]:
        """把评测产物的一行导入为本库可标注轨迹；标签必须随后显式给出。"""
        with state.lock:
            return _json(
                training_import.import_eval_case(state.results(), state.rsi(), state.database, body)
            )

    return router
