"""评测任务模板、启动、状态与日志接口。

读接口（模板、列表、状态、日志）只需要只读能力；启动与取消需要
``--allow-jobs``。argv 完全由白名单模板构造，接口层不提供任何绕过途径，
也绝不接受 ``--agent-argv`` / ``--model`` / ``--api-key-env`` 之类的参数。
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends

from dmsa.console.app_state import AppState
from dmsa.console.serializers import jsonable, with_official_badge
from dmsa.console.services.job_store import DEFAULT_MAX_JOBS
from dmsa.errors import ConsoleError


def _launch_request(body: dict[str, Any] | None) -> tuple[str, dict[str, Any]]:
    """校验启动请求体，返回 ``(template, params)``。"""
    payload = body if isinstance(body, dict) else {}
    template = payload.get("template")
    params = payload.get("params", {})
    if not isinstance(template, str) or not template:
        raise ConsoleError("template must be a non-empty string")
    if not isinstance(params, dict):
        raise ConsoleError("params must be an object")
    return template, params


def _matrix_request(
    body: dict[str, Any] | None,
) -> tuple[str, dict[str, Any], dict[str, Any], int]:
    """校验参数矩阵请求体，返回 ``(template, base, grid, max_jobs)``。"""
    payload = body if isinstance(body, dict) else {}
    template = payload.get("template")
    base = payload.get("base", {})
    grid = payload.get("grid", {})
    max_jobs = payload.get("max_jobs", DEFAULT_MAX_JOBS)
    if not isinstance(template, str) or not template:
        raise ConsoleError("template must be a non-empty string")
    if not isinstance(base, dict):
        raise ConsoleError("base must be an object")
    if not isinstance(grid, dict):
        raise ConsoleError("grid must be an object")
    if isinstance(max_jobs, bool) or not isinstance(max_jobs, int):
        raise ConsoleError("max_jobs must be an integer")
    return template, base, grid, max_jobs


def build_router(state: AppState) -> APIRouter:
    """构造评测任务路由。"""
    router = APIRouter(tags=["eval-jobs"], dependencies=[Depends(state.security.read)])

    @router.get("/eval/templates")
    def list_templates() -> dict[str, Any]:
        """返回白名单模板与参数说明，供前端渲染启动表单。"""
        templates = state.jobs().templates()
        body: dict[str, Any] = jsonable({"templates": templates, "count": len(templates)})
        return with_official_badge(body)

    @router.get("/eval/jobs")
    def list_jobs(status: str | None = None) -> dict[str, Any]:
        """返回全部任务快照（排队、运行与历史任务），按启动时间倒序。"""
        jobs = state.jobs().list(status)
        body: dict[str, Any] = jsonable({"jobs": jobs, "count": len(jobs)})
        return with_official_badge(body)

    @router.post("/eval/jobs", dependencies=[Depends(state.security.job)])
    def launch_job(body: Annotated[dict[str, Any] | None, Body()] = None) -> dict[str, Any]:
        """按白名单模板启动评测子进程；需要 ``--allow-jobs``。"""
        template, params = _launch_request(body)
        snapshot: dict[str, Any] = jsonable(state.jobs().launch(template, params))
        return with_official_badge(snapshot)

    @router.post("/eval/jobs/matrix", dependencies=[Depends(state.security.job)])
    def enqueue_matrix(body: Annotated[dict[str, Any] | None, Body()] = None) -> dict[str, Any]:
        """按参数矩阵批量排队；非法组合只出现在 ``rejected`` 里，需要 ``--allow-jobs``。"""
        template, base, grid, max_jobs = _matrix_request(body)
        queued: dict[str, Any] = jsonable(
            state.jobs().enqueue_matrix(template, base, grid, max_jobs)
        )
        return with_official_badge(queued)

    @router.get("/eval/jobs/{job_id}")
    def get_job(job_id: str) -> dict[str, Any]:
        """返回单个任务快照。"""
        snapshot: dict[str, Any] = jsonable(state.jobs().get(job_id))
        return with_official_badge(snapshot)

    @router.get("/eval/jobs/{job_id}/log")
    def get_job_log(job_id: str, offset: int = 0, limit: int = 20000) -> dict[str, Any]:
        """增量读取任务日志，返回 ``offset`` / ``text`` / ``size`` / ``eof``。"""
        chunk: dict[str, Any] = jsonable(state.jobs().log(job_id, offset, limit))
        return with_official_badge(chunk)

    @router.post("/eval/jobs/{job_id}/cancel", dependencies=[Depends(state.security.job)])
    def cancel_job(job_id: str) -> dict[str, Any]:
        """终止运行中的评测子进程；需要 ``--allow-jobs``。"""
        snapshot: dict[str, Any] = jsonable(state.jobs().cancel(job_id))
        return with_official_badge(snapshot)

    return router
