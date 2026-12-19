"""后台连接检查与批量状态查询。"""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Depends

from dmsa.console.app_state import AppState
from dmsa.console.comparison import config, experiments, health
from dmsa.console.comparison.store import Json
from dmsa.errors import ConsoleError


def attach_checks(router: APIRouter, state: AppState) -> None:
    """先于动态项目路径注册。"""
    runner = state.comparison
    store = runner.store
    settings = state.settings
    job = [Depends(state.security.job)]

    @router.post("/systems/checks", dependencies=job, status_code=202)
    def enqueue(body: dict[str, Any]) -> Json:
        """提交前先校验整批，轻检和完整测试都在后台执行。"""
        keys = body.get("ids")
        kind = body.get("kind")
        interval = body.get("interval", 60)
        if (
            not isinstance(keys, list)
            or not 1 <= len(keys) <= 128
            or not all(isinstance(k, str) for k in keys)
            or kind not in ("light", "full")
            or interval not in (0, 30, 60, 300)
        ):
            raise ConsoleError("invalid check request")
        top = config.obj(body.get("top_k", {}))
        with store.open() as db:
            batch = [
                health.configured(experiments.read_system(db, k), top.get(k))
                for k in dict.fromkeys(keys)
            ]
        if kind == "full":
            for s in batch:
                config.check_service(s, settings.allow_models)
            for s in batch:
                runner.checks.full(s, runner.probe)
        else:
            runner.checks.light(batch, runner.inspect, interval)
        return {"accepted": len(batch)}

    @router.get("/systems/health")
    def current(top_k: str = "{}") -> Json:
        """只读最新检查结果，支持向导临时参数。"""
        try:
            top = config.obj(json.loads(top_k))
        except (ValueError, RecursionError) as exc:
            raise ConsoleError("invalid check parameters") from exc
        with store.open() as db:
            items = {}
            for key, raw in db.execute("SELECT id,config FROM systems"):
                s = health.configured(json.loads(raw), top.get(key))
                items[key] = health.summary(db, s)
            return {"items": items, "pending": bool(runner.checks.pending)}
