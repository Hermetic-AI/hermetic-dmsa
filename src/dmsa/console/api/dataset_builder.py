"""清单构建器：列出、创建、更新、生成干扰项与导出合成任务清单。

写入只落在 ``settings.manifests_root`` 之下，``manifest_id`` 必须是简单 slug，
并且每次落盘前都先过 :mod:`dmsa.console.services.manifest_validator`。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends

from dmsa.console.app_state import AppState
from dmsa.console.path_guard import resolve_within
from dmsa.console.serializers import jsonable, redact_path
from dmsa.console.services import distractor_gen, manifest_validator
from dmsa.errors import ConsoleError

JsonBody = Annotated[dict[str, Any], Body()]


def _json(value: Any) -> dict[str, Any]:
    """把服务层结果规范成 JSON 友好的字典。"""
    payload: dict[str, Any] = jsonable(value)
    return payload


def _text(body: dict[str, Any], key: str) -> str:
    """取出请求体里必填的非空文本字段。"""
    value = body.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ConsoleError(f"{key} must be nonempty text")
    return value


def _manifest_path(state: AppState, manifest_id: str) -> Path:
    """把清单 ID 解析成 ``manifests_root`` 内的文件路径。"""
    slug = manifest_validator.manifest_slug(manifest_id)
    try:
        return resolve_within(state.settings.manifests_root, f"{slug}.json")
    except ConsoleError as exc:
        raise ConsoleError("manifest_id escapes the manifests directory") from exc


def _require_manifest(body: dict[str, Any]) -> dict[str, Any]:
    """取出并校验请求体里的清单对象。"""
    manifest = body.get("manifest")
    if not isinstance(manifest, dict):
        raise ConsoleError("manifest must be an object")
    return manifest_validator.validate_manifest(manifest)


def _write(path: Path, manifest: dict[str, Any]) -> None:
    """把已校验的清单原子地写到磁盘。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _describe(
    state: AppState, manifest_id: str, path: Path, manifest: dict[str, Any]
) -> dict[str, Any]:
    """返回清单的落盘信息与摘要。"""
    return {
        "manifest_id": manifest_id,
        "path": redact_path(state.settings.repo_root, path),
        "bytes": path.stat().st_size,
        **manifest_validator.summarize(manifest),
    }


def build_router(state: AppState) -> APIRouter:
    """构造清单构建路由。"""
    router = APIRouter(tags=["manifests"])

    @router.get("/manifests", dependencies=[Depends(state.security.read)])
    def list_manifests() -> dict[str, Any]:
        """列出可写清单目录里的全部清单及其校验状态。"""
        root = state.settings.manifests_root
        items: list[dict[str, Any]] = []
        if root.is_dir():
            for path in sorted(root.glob("*.json")):
                stat = path.stat()
                try:
                    summary = manifest_validator.summarize(manifest_validator.load_manifest(path))
                    valid = True
                except ConsoleError:
                    summary = {}
                    valid = False
                items.append(
                    {
                        "manifest_id": path.stem,
                        "path": redact_path(state.settings.repo_root, path),
                        "bytes": stat.st_size,
                        "modified_at": stat.st_mtime,
                        "valid": valid,
                        **summary,
                    }
                )
        return _json(
            {
                "items": items,
                "total": len(items),
                "root": redact_path(state.settings.repo_root, root),
            }
        )

    @router.post("/manifests", dependencies=[Depends(state.security.write)])
    def create_manifest(body: JsonBody) -> dict[str, Any]:
        """新建清单；已存在时报错，替换请用 PUT。"""
        manifest_id = manifest_validator.manifest_slug(body.get("manifest_id"))
        path = _manifest_path(state, manifest_id)
        if path.is_file():
            raise ConsoleError("manifest already exists; use PUT to replace it")
        manifest = _require_manifest(body)
        _write(path, manifest)
        return _json({"created": True, **_describe(state, manifest_id, path, manifest)})

    @router.put("/manifests/{manifest_id}", dependencies=[Depends(state.security.write)])
    def update_manifest(manifest_id: str, body: JsonBody) -> dict[str, Any]:
        """整体替换清单；写入前必须通过 v1 校验。"""
        path = _manifest_path(state, manifest_id)
        existed = path.is_file()
        manifest = _require_manifest(body)
        _write(path, manifest)
        return _json({"created": not existed, **_describe(state, manifest_id, path, manifest)})

    @router.post(
        "/manifests/{manifest_id}/distractors", dependencies=[Depends(state.security.write)]
    )
    def generate_distractors(manifest_id: str, body: JsonBody) -> dict[str, Any]:
        """为指定任务确定性生成干扰项并写回清单。"""
        path = _manifest_path(state, manifest_id)
        if not path.is_file():
            raise ConsoleError("unknown manifest id")
        manifest = manifest_validator.load_manifest(path)
        task_id = _text(body, "task_id")
        task = next((item for item in manifest["tasks"] if item.get("id") == task_id), None)
        if task is None:
            raise ConsoleError("unknown task id")
        generated = distractor_gen.generate_distractors(
            task,
            count=body.get("count", 10),
            seed=body.get("seed", 17),
            kinds=body.get("kinds", distractor_gen.KINDS),
        )
        mode = str(body.get("mode") or "append")
        if mode not in {"append", "replace"}:
            raise ConsoleError("mode must be append or replace")
        existing = list(task.get("distractors", []))
        task["distractors"] = generated if mode == "replace" else existing + generated
        _write(path, manifest)
        return _json(
            {
                "task_id": task_id,
                "mode": mode,
                "generated": generated,
                "task_distractors": len(task["distractors"]),
                **_describe(state, manifest_id, path, manifest),
            }
        )

    @router.get("/manifests/{manifest_id}/export", dependencies=[Depends(state.security.read)])
    def export_manifest(manifest_id: str) -> dict[str, Any]:
        """导出清单全文，供前端下载或直接交给基准脚本。"""
        path = _manifest_path(state, manifest_id)
        if not path.is_file():
            raise ConsoleError("unknown manifest id")
        manifest = manifest_validator.load_manifest(path)
        return _json(
            {
                "manifest_id": manifest_validator.manifest_slug(manifest_id),
                "filename": path.name,
                "path": redact_path(state.settings.repo_root, path),
                "bytes": path.stat().st_size,
                "manifest": manifest,
            }
        )

    return router
