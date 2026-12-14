"""基础检索接口：词面稀疏检索与召回解释（只读）。

检索虽然不写记忆，但必须经过进程内共享的 :class:`CodingMemory` 连接，因此统一
在 ``state.lock`` 下执行，避免与写操作交错时观察到未提交的数据。策略覆盖只接受
白名单字段，其余一律报错而不是静默忽略。
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any, cast

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field

from dmsa.console.app_state import AppState
from dmsa.console.serializers import jsonable
from dmsa.console.services.scope_utils import split_scope_key
from dmsa.errors import ConsoleError
from dmsa.memory import SearchPolicy
from dmsa.observability import get_logger

_logger = get_logger("dmsa.console.api.search")

MAX_QUERY_LENGTH = 2000
MAX_TOP_K = 100
MAX_SCOPE_LENGTH = 200
MAX_HOPS = 3
POLICY_FIELDS = frozenset(
    {
        "exact_weight",
        "sparse_weight",
        "dense_weight",
        "experience_weight",
        "anchor_weight",
        "candidate_limit",
        "evidence_limit",
        "max_chars",
        "max_tokens",
        "score_floor_ratio",
        "stale_penalty",
        "trust_weight",
        "per_path_limit",
        "per_session_limit",
        "min_evidence",
        "neighbor_window",
        "redundancy_threshold",
        "lineage_window",
    }
)


class SearchRequest(BaseModel):
    """检索请求：查询、作用域、条数上限与可选策略覆盖。"""

    model_config = ConfigDict(extra="forbid")

    query: str = Field(min_length=1, max_length=MAX_QUERY_LENGTH)
    scope: str | None = Field(default=None, max_length=MAX_SCOPE_LENGTH)
    repo: str = Field(default="", max_length=MAX_SCOPE_LENGTH)
    top_k: int = Field(default=5, ge=1, le=MAX_TOP_K)
    policy: dict[str, float | int] | None = None


class ExplainRequest(SearchRequest):
    """召回解释请求：在检索请求之上追加迭代跳数。"""

    hops: int = Field(default=1, ge=1, le=MAX_HOPS)


def sanitize_policy(base: SearchPolicy, overrides: dict[str, Any] | None) -> SearchPolicy | None:
    """按白名单过滤策略覆盖项；未给出覆盖时返回 None 以沿用默认策略。"""
    if not overrides:
        return None
    unknown = sorted(set(overrides) - POLICY_FIELDS)
    if unknown:
        raise ConsoleError(f"unsupported policy field: {', '.join(unknown)}")
    return replace(base, **overrides)


def resolve_scope(state: AppState, scope: str | None, repo: str) -> tuple[str, str]:
    """解析检索作用域：未给出时回落到库内唯一作用域。

    ``/api/facets`` 给出的复合分区键（``user#repo``）不能直接回传给记忆层，因此
    统一用 :func:`split_scope_key` 拆回用户与仓库两个维度；库内存在多个作用域时
    必须显式给出 scope。
    """
    if scope:
        return split_scope_key(scope, repo)
    with state.lock:
        rows = (
            state.memory()
            .store.db.execute("SELECT DISTINCT user_id FROM chunks ORDER BY user_id LIMIT 2")
            .fetchall()
        )
    if len(rows) != 1:
        raise ConsoleError("scope is required when the database holds multiple scopes")
    user_id, _, fallback_repo = str(rows[0][0]).partition("#")
    return user_id, repo or fallback_repo


def build_router(state: AppState) -> APIRouter:
    """构造基础检索路由。"""
    router = APIRouter(tags=["search"], dependencies=[Depends(state.security.read)])

    @router.post("/search/sparse")
    def search_sparse(body: SearchRequest) -> dict[str, Any]:
        """词面稀疏检索：默认关闭稠密通道，返回带分数的证据。"""
        scope, repo = resolve_scope(state, body.scope, body.repo)
        with state.lock:
            memory = state.memory()
            policy = sanitize_policy(replace(memory.policy, dense_weight=0.0), body.policy)
            hits = memory.search(body.query, scope, body.top_k, policy, repo=repo)
        _logger.info("console sparse search", scope=scope, hits=len(hits))
        return cast(
            dict[str, Any],
            jsonable(
                {
                    "scope": scope,
                    "repo": repo,
                    "hits": [
                        {"id": hit.id, "content": hit.content, "score": round(hit.score, 6)}
                        for hit in hits
                    ],
                }
            ),
        )

    @router.post("/search/explain")
    def search_explain(body: ExplainRequest) -> dict[str, Any]:
        """召回解释检索：返回每轮迭代与每条证据的命中通道、命中词项。"""
        scope, repo = resolve_scope(state, body.scope, body.repo)
        with state.lock:
            memory = state.memory()
            policy = sanitize_policy(memory.policy, body.policy)
            explanation = memory.search_explained(
                body.query, scope, body.top_k, policy=policy, repo=repo, hops=body.hops
            )
        return cast(
            dict[str, Any], jsonable({"scope": scope, "repo": repo, **explanation.to_dict()})
        )

    return router
