"""数据集文件浏览与预览接口（只读）。

``key`` 用 path 转换器接收，因为清单里的 key 形如 ``gh:owner/repo``；越界路径、
符号链接逃逸与超大文件都在服务层被拒绝或降级为元数据。
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends

from dmsa.console.app_state import AppState
from dmsa.console.comparison.datasets import preview
from dmsa.console.serializers import jsonable
from dmsa.console.services import dataset_files, dataset_registry


def _json(value: Any) -> dict[str, Any]:
    """把服务层结果规范成 JSON 友好的字典。"""
    payload: dict[str, Any] = jsonable(value)
    return payload


def build_router(state: AppState) -> APIRouter:
    """构造数据集浏览与预览路由。"""
    router = APIRouter(tags=["datasets"], dependencies=[Depends(state.security.read)])

    @router.get("/datasets/{key:path}/files")
    def get_files(key: str, path: str = "", depth: int = 1, limit: int = 200) -> dict[str, Any]:
        """列出数据集目录下的文件；深度与条数都有上限。"""
        entry = dataset_registry.find(state.settings, key)
        return _json(dataset_files.list_files(entry, path, depth, limit))

    @router.get("/datasets/{key:path}/preview")
    def get_preview(
        key: str, path: str = "", limit: int = dataset_files.MAX_PREVIEW_RECORDS
    ) -> dict[str, Any]:
        """预览数据集文件；超过 32 MB 只回元数据与本地读取提示。"""
        if key.startswith("ds_") and not path:
            return preview(state.comparison.store, state.settings, key, limit)
        entry = dataset_registry.find(state.settings, key)
        return _json(dataset_files.preview(entry, path, limit))

    return router
