"""高级检索接口：稠密混合、时序回看与 RSI 活动策略检索（只读）。

三个接口都通过进程内共享的 :class:`CodingMemory` 连接执行，并在 ``state.lock``
下串行化；RSI 检索额外返回可提交反馈的轨迹 ID。
"""

from __future__ import annotations

from typing import Any, cast

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field

from dmsa.console.api.search_basic import (
    MAX_QUERY_LENGTH,
    MAX_SCOPE_LENGTH,
    MAX_TOP_K,
    SearchRequest,
    resolve_scope,
    sanitize_policy,
)
from dmsa.console.app_state import AppState
from dmsa.console.serializers import jsonable
from dmsa.errors import ConsoleError
from dmsa.memory import AsOf, HybridPolicy
from dmsa.observability import get_logger

_logger = get_logger("dmsa.console.api.search_advanced")

HYBRID_POLICY_FIELDS = frozenset(
    {
        "dense_weight",
        "agreement_bonus",
        "redundancy_penalty",
        "rerank_delta",
        "rerank_depth",
        "dense_min_similarity",
    }
)


class HybridRequest(SearchRequest):
    """混合检索请求：追加融合与重排参数覆盖。"""

    hybrid_policy: dict[str, float | int] | None = None


class AsOfRequest(SearchRequest):
    """时序回看请求：写入序号与写入时刻至少给出一种。"""

    as_of_revision: int | None = Field(default=None, ge=0)
    as_of_timestamp: int | None = Field(default=None, ge=0)


class RsiRequest(BaseModel):
    """RSI 检索请求：策略由活动策略决定，因此不接受策略覆盖。"""

    model_config = ConfigDict(extra="forbid")

    query: str = Field(min_length=1, max_length=MAX_QUERY_LENGTH)
    scope: str | None = Field(default=None, max_length=MAX_SCOPE_LENGTH)
    repo: str = Field(default="", max_length=MAX_SCOPE_LENGTH)
    top_k: int = Field(default=5, ge=1, le=MAX_TOP_K)
    task_id: str | None = Field(default=None, max_length=MAX_SCOPE_LENGTH)
    dense: bool = False


def sanitize_hybrid_policy(overrides: dict[str, Any] | None) -> HybridPolicy | None:
    """按白名单过滤混合检索参数覆盖；未给出覆盖时返回 None。"""
    if not overrides:
        return None
    unknown = sorted(set(overrides) - HYBRID_POLICY_FIELDS)
    if unknown:
        raise ConsoleError(f"unsupported hybrid_policy field: {', '.join(unknown)}")
    return HybridPolicy(**overrides)


def build_router(state: AppState) -> APIRouter:
    """构造高级检索路由。"""
    router = APIRouter(tags=["search"], dependencies=[Depends(state.security.read)])

    @router.post("/search/hybrid")
    def search_hybrid(body: HybridRequest) -> dict[str, Any]:
        """稠密混合检索：返回每条证据的通道贡献、一致通道数与重排增量。"""
        scope, repo = resolve_scope(state, body.scope, body.repo)
        with state.lock:
            memory = state.memory()
            policy = sanitize_policy(memory.policy, body.policy)
            hybrid = sanitize_hybrid_policy(body.hybrid_policy)
            result = memory.search_hybrid(
                body.query, scope, body.top_k, policy=policy, repo=repo, hybrid=hybrid
            )
        return cast(dict[str, Any], jsonable({"scope": scope, "repo": repo, **result.to_dict()}))

    @router.post("/search/as-of")
    def search_as_of(body: AsOfRequest) -> dict[str, Any]:
        """时序回看检索：按写入序号或写入时刻复现当时可见的记忆。"""
        if body.as_of_revision is None and body.as_of_timestamp is None:
            raise ConsoleError("as_of_revision or as_of_timestamp is required")
        scope, repo = resolve_scope(state, body.scope, body.repo)
        as_of = AsOf(revision=body.as_of_revision, timestamp=body.as_of_timestamp)
        with state.lock:
            memory = state.memory()
            policy = sanitize_policy(memory.policy, body.policy)
            result = memory.search_as_of(
                body.query, scope, body.top_k, as_of, policy=policy, repo=repo
            )
        return cast(dict[str, Any], jsonable({"scope": scope, "repo": repo, **result.to_dict()}))

    @router.post("/search/rsi")
    def search_rsi(body: RsiRequest) -> dict[str, Any]:
        """RSI 活动策略检索：返回命中证据与可提交反馈的轨迹 ID。"""
        scope, repo = resolve_scope(state, body.scope, body.repo)
        with state.lock:
            payload = state.rsi().search(
                body.query, scope, body.top_k, body.task_id, dense=body.dense, repo=repo
            )
        _logger.info("console rsi search", scope=scope, trace_id=payload["trace_id"])
        return cast(
            dict[str, Any],
            jsonable(
                {
                    "scope": scope,
                    "repo": repo,
                    "trace_id": payload["trace_id"],
                    "policy_version": payload["policy_version"],
                    "hits": payload["data"],
                }
            ),
        )

    return router
