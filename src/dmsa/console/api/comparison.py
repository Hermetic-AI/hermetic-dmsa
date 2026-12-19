"""数据集、记忆系统和横向实验的控制台 HTTP 合约。"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, Request
from fastapi.responses import StreamingResponse

from dmsa.console.api.system_checks import attach_checks
from dmsa.console.app_state import AppState
from dmsa.console.comparison import (
    config,
    dataset_import,
    dataset_pages,
    datasets,
    experiments,
    health,
    reports,
)
from dmsa.console.comparison.profiles import project_profile
from dmsa.console.comparison.store import Json, encode, one, uid
from dmsa.console.serializers import with_official_badge as badge
from dmsa.errors import ConfigError, ConsoleError
from dmsa.local_config import project_params


async def _body(request: Request) -> Json:
    """不把校验失败的原始输入放入 422 响应。"""
    try:
        payload = config.obj(await request.json())
        encode(payload)
        return payload
    except (ValueError, RecursionError) as exc:
        raise ConsoleError("expected JSON object") from exc


Body = Annotated[Json, Depends(_body)]


async def _upload(request: Request) -> Json:
    """仅导入接口限制传输体积，包括无 Content-Length 的分块请求。"""
    raw = bytearray()
    async for chunk in request.stream():
        if len(raw) + len(chunk) > dataset_import.MAX_REQUEST:
            raise ConsoleError("请求过大，请分批导入。")
        raw.extend(chunk)
    try:
        return config.obj(json.loads(raw))
    except (ValueError, RecursionError) as exc:
        raise ConsoleError("导入请求需要 JSON 对象。") from exc


Upload = Annotated[Json, Depends(_upload)]


def build_router(state: AppState) -> APIRouter:
    """沿用同源检查、认证、能力开关和审计。"""
    router = APIRouter(tags=["comparison"], dependencies=[Depends(state.security.read)])
    write = [Depends(state.security.write)]
    job = [Depends(state.security.job)]
    runner = state.comparison
    store = runner.store
    settings = state.settings

    @router.post("/datasets/check")
    def check_dataset(body: Upload) -> Json:
        """不保存内容，检查上传文件或预览路径引用。"""
        return dataset_import.process(store, settings, body, False)

    @router.post("/datasets/import", dependencies=write)
    def import_dataset(body: Upload) -> Json:
        """保存标准化副本与固定全量切片。"""
        return dataset_import.process(store, settings, body, True)

    @router.post("/datasets", dependencies=write)
    def register(body: Body) -> Json:
        """注册本地输入。"""
        return datasets.register(store, settings, body)

    @router.get("/datasets/{key}")
    def dataset(key: str) -> Json:
        """读取数据集和命名切片。"""
        with store.open() as db:
            return datasets.describe(db, settings, key)

    @router.get("/datasets/{key}/samples")
    def samples(
        key: str,
        offset: Annotated[int, Query(ge=0, le=2**63 - 1)] = 0,
        limit: Annotated[int, Query(ge=1, le=500)] = 500,
        q: Annotated[str, Query(max_length=512)] = "",
    ) -> Json:
        """按原顺序浏览或搜索全量标准化样本。"""
        return dataset_pages.page(store, settings, key, offset, limit, q)

    @router.get("/datasets/{key}/samples/{position}")
    def sample(key: str, position: Annotated[int, Path(ge=0, le=2**63 - 1)]) -> Json:
        """读取一条完整样本及其对话。"""
        return dataset_pages.detail(store, settings, key, position)

    @router.get("/datasets/{key}/splits")
    def splits(key: str) -> Json:
        """列出冻结切片。"""
        return {"items": dataset(key)["splits"]}

    @router.post("/datasets/{key}/splits", dependencies=write)
    def add_split(key: str, body: Body) -> Json:
        """抽样或全量冻结。"""
        return datasets.split(store, settings, key, body)

    @router.get("/systems")
    def systems() -> Json:
        """仅返回校验过的开关，不暴露其他 TOML 段，文件出错时旧项目仍可读。"""
        settings_data: Json = {}
        try:
            settings_data = {
                "retrieval_defaults": project_profile({}),
                "parameter_defaults": project_params(),
            }
        except (ConfigError, ConsoleError) as exc:
            settings_data["retrieval_error"] = exc.message
        with store.open() as db:
            return {
                **settings_data,
                "retrieval_trials": True,
                "condition_trials": True,
                "field_search_trials": True,
                "field_revision_trials": True,
                "semantic_revision_trials": True,
                "compiled_revision_trials": True,
                "domain_layer_trials": True,
                "answer_verification": True,
                "direct_evidence": True,
                "items": [
                    config.public(s) | {"health": health.summary(db, s)}
                    for row in db.execute("SELECT config FROM systems ORDER BY rowid DESC")
                    for s in [json.loads(row[0])]
                ],
            }

    @router.post("/systems", dependencies=write)
    def add_system(body: Body) -> Json:
        """注册记忆项目。"""
        key = uid("sys")
        data = config.system(body, key)
        with store.open(True) as db:
            db.execute("INSERT INTO systems VALUES(?,?)", (key, encode(data)))
        return config.public(data)

    attach_checks(router, state)

    @router.get("/systems/{key}")
    def system(key: str) -> Json:
        """返回脱敏配置。"""
        with store.open() as db:
            return config.public(experiments.read_system(db, key))

    @router.patch("/systems/{key}", dependencies=write)
    @router.put("/systems/{key}", dependencies=write)
    def update(key: str, body: Body) -> Json:
        """部分修改；已掩码的请求头只在同一来源保留。"""
        with store.open(True) as db:
            previous = experiments.read_system(db, key)
            if "connection" in body:
                conn = config.obj(body["connection"])
                old = previous["connection"]
                for k, v in config.obj(conn.get("headers", {})).items():
                    if v == "***":
                        if old.get("base_url") != conn.get("base_url") or k not in old.get(
                            "headers", {}
                        ):
                            raise ConsoleError("please supply a new credential reference")
                        conn["headers"][k] = old["headers"][k]
            data = config.system(previous | body, key)
            db.execute("UPDATE systems SET config=? WHERE id=?", (encode(data), key))
        return config.public(data)

    @router.delete("/systems/{key}", dependencies=write)
    def remove(key: str) -> Json:
        """移除注册，历史运行不受影响。"""
        with store.open(True) as db:
            experiments.read_system(db, key)
            db.execute("DELETE FROM systems WHERE id=?", (key,))
        return {"id": key, "ok": True}

    @router.post("/systems/{key}/dry-run", dependencies=job)
    def probe(key: str) -> Json:
        """隔离试跑。"""
        with store.open() as db:
            snapshot = experiments.read_system(db, key)
        config.check_service(snapshot, settings.allow_models)
        return badge(runner.checks.full(snapshot, runner.probe).result())

    @router.get("/experiments")
    def history() -> Json:
        """按创建顺序倒序列出实验。"""
        with store.open() as db:
            return badge(
                {
                    "items": [
                        experiments.describe(db, row[0])
                        for row in db.execute("SELECT id FROM experiments ORDER BY rowid DESC")
                    ]
                }
            )

    @router.get("/experiments/{exp}")
    def detail(exp: str) -> Json:
        """读取冻结快照和进度。"""
        with store.open() as db:
            return badge(experiments.describe(db, exp))

    @router.post("/experiments", dependencies=job)
    def launch(body: Body) -> Json:
        """启动横向实验。"""
        exp = experiments.create(store, body, settings.allow_models)
        runner.submit(exp)
        return detail(exp)

    @router.post("/experiments/{exp}/retry-failed", dependencies=job)
    def retry(exp: str) -> Json:
        """重试失败检查点。"""
        experiments.retry(store, exp, settings.allow_models)
        runner.submit(exp)
        return detail(exp)

    @router.get("/experiments/{exp}/compare")
    def compare(exp: str, group_by: str = "", category: str = "") -> Json:
        """汇总指标。"""
        with store.open() as db:
            return badge(reports.compare(db, exp, group_by, category))

    @router.get("/experiments/{exp}/cases")
    def cases(
        exp: str, diff_only: bool = False, category: str = "", limit: int = 50, offset: int = 0
    ) -> Json:
        """同题并排，支持只看得分分歧。"""
        with store.open() as db:
            return badge(reports.cases(db, exp, diff_only, category, limit, offset))

    @router.get("/experiments/{exp}/stream")
    def stream(exp: str, request: Request) -> StreamingResponse:
        """使用持久事件游标补发后续进度，终态自动结束。"""
        detail(exp)
        try:
            after = int(request.headers.get("last-event-id", "0"))
            if not 0 <= after < 2**63:
                raise ConsoleError("invalid event cursor")
        except ValueError as exc:
            raise ConsoleError("invalid event cursor") from exc

        def poll(cursor: int) -> tuple[str, list[tuple[int, str]]]:
            with store.open() as db:
                status = one(db, "SELECT status FROM experiments WHERE id=?", exp)[0]
                rows = db.execute(
                    """SELECT seq,body FROM events WHERE experiment_id=?
                                 AND seq>? ORDER BY seq LIMIT 100""",
                    (exp, cursor),
                ).fetchall()
                return status, rows

        async def events() -> AsyncIterator[str]:
            cursor = after
            idle = 0
            yield ": connected\n\n"
            while True:
                status, rows = await asyncio.to_thread(poll, cursor)
                for cursor, body in rows:
                    yield f"id: {cursor}\ndata: {body}\n\n"
                if len(rows) == 100:
                    continue
                if status not in experiments.ACTIVE:
                    break
                idle = 0 if rows else idle + 1
                if idle % 50 == 49:
                    yield ": ping\n\n"
                await asyncio.sleep(0.2)

        return StreamingResponse(
            events(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    return router
