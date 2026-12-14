"""RSI 写接口：显式反馈、回滚，以及必须走后台任务的进化与提案器比较。

``IntegratedRSI.evolve`` 持锁并以 ``top_k=100`` 回放，``compare_proposers`` 同样
要跑多轮回放，因此两者一律通过 :meth:`JobManager.launch_callable` 在后台线程
执行，接口只返回任务快照。``scope`` 允许是 ``/api/facets`` 给出的 ``user#repo``
分区键：``rsi_*`` 表按记忆层 ``user_id`` 存放，梯度层调用前统一拆键，任务名与
响应里的 ``scope`` 回显调用方传入的原值。
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, Request

from dmsa.console.app_state import AppState
from dmsa.console.serializers import jsonable
from dmsa.console.services import rsi_service
from dmsa.console.services.scope_utils import split_scope_key
from dmsa.errors import ConsoleError
from dmsa.gradient.meta_evolution import DEFAULT_BUDGET_REPLAYS, PROPOSERS, compare_proposers
from dmsa.gradient.policy import OfflineRSIError

MAX_BUDGET_REPLAYS = 20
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


def _disabled_proposer() -> Any:
    """未获模型授权时的提案器占位：直接失败，由比较器记为 unavailable。"""
    raise OfflineRSIError("model proposers are disabled for this comparison")


def build_router(state: AppState) -> APIRouter:
    """构造 RSI 写路由。"""
    router = APIRouter(tags=["rsi"])

    @router.post("/rsi/feedback", dependencies=[Depends(state.security.write)])
    def post_feedback(body: JsonBody) -> dict[str, Any]:
        """写入显式检索反馈；``relevant_ids`` 必须由调用方给出。"""
        return _json(rsi_service.record_feedback(state.database, body))

    @router.post("/rsi/rollback", dependencies=[Depends(state.security.write)])
    def post_rollback(body: JsonBody) -> dict[str, Any]:
        """把 scope 回滚到已存储的策略版本。"""
        scope = _text(body, "scope")
        version = _text(body, "version")
        user_id, _repo = split_scope_key(scope)
        try:
            state.rsi().rollback(user_id, version)
        except OfflineRSIError as exc:
            raise ConsoleError(exc.message) from exc
        return {"scope": scope, "version": version, "rolled_back": True}

    @router.post("/rsi/evolve", dependencies=[Depends(state.security.job)])
    def post_evolve(body: JsonBody) -> dict[str, Any]:
        """在后台任务里执行策略进化；立即返回任务快照。"""
        scope = _text(body, "scope")
        user_id, _repo = split_scope_key(scope)
        rsi = state.rsi()
        job = state.jobs().launch_callable(f"rsi-evolve:{scope}", lambda: rsi.evolve(user_id))
        return _json(job)

    @router.post("/rsi/meta-compare", dependencies=[Depends(state.security.job)])
    def post_meta_compare(request: Request, body: JsonBody) -> dict[str, Any]:
        """在后台任务里比较提案器；请求模型提案时额外要求模型能力。"""
        scope = _text(body, "scope")
        user_id, _repo = split_scope_key(scope)
        budget = body.get("budget_replays", DEFAULT_BUDGET_REPLAYS)
        if type(budget) is not int or not len(PROPOSERS) <= budget <= MAX_BUDGET_REPLAYS:
            raise ConsoleError(
                "budget_replays must be an integer between "
                f"{len(PROPOSERS)} and {MAX_BUDGET_REPLAYS}"
            )
        models = bool(body.get("models", False))
        if models:
            state.security.model(request)
        factory = None if models else _disabled_proposer
        rsi = state.rsi()

        def run() -> dict[str, Any]:
            """执行提案器比较并返回可序列化证据。"""
            report = compare_proposers(
                rsi, user_id, budget_replays=budget, proposer_factory=factory
            )
            payload: dict[str, Any] = jsonable(report.to_dict())
            return payload

        return _json(state.jobs().launch_callable(f"rsi-meta-compare:{scope}", run))

    return router
