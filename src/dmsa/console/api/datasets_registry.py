"""数据集注册表接口（只读）。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends

from dmsa.console.app_state import AppState
from dmsa.console.comparison.datasets import describe
from dmsa.console.serializers import jsonable
from dmsa.console.services import dataset_registry


def build_router(state: AppState) -> APIRouter:
    """构造数据集注册表路由。"""
    router = APIRouter(tags=["datasets"], dependencies=[Depends(state.security.read)])

    @router.get("/datasets")
    def list_datasets() -> dict[str, Any]:
        """返回合并后的数据集注册表；路径一律脱敏成相对仓库根的标签。"""
        payload: dict[str, Any] = jsonable(dataset_registry.registry(state.settings))
        payload["registered"] = []
        store = state.comparison.store
        if store.path.is_file():
            with store.open() as db:
                payload["registered"] = [
                    describe(db, state.settings, row[0])
                    for row in db.execute("SELECT id FROM datasets ORDER BY rowid DESC")
                ]
        return payload

    return router
