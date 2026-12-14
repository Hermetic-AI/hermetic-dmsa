"""静态前端挂载：零构建、零 CDN，随 wheel 一起分发。"""

from __future__ import annotations

from importlib.resources import files
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from dmsa.observability import get_logger

_logger = get_logger("dmsa.console.static")


def static_directory() -> Path:
    """返回随包分发的静态资源目录。"""
    return Path(str(files("dmsa.console").joinpath("static")))


def mount_static(app: FastAPI) -> None:
    """把静态目录挂到根路径；必须在 API 路由注册之后调用。"""
    directory = static_directory()
    if not directory.is_dir():
        _logger.warning("console static directory is missing", path=str(directory))
        return
    app.mount("/", StaticFiles(directory=directory, html=True), name="console-static")
