"""治理只读接口：信任报告、有效性、冲突、流程、合并与迁移记录。

可选表在旧库里可能不存在：缺表一律按空列表返回，而不是让整个接口 500。
信任报告、有效性、冲突与合并迁移记录复用 stdio MCP 已有的载荷构造器。
``/api/facets`` 给出的是 ``user#repo`` 分区键，而记忆层与 stdio MCP 分别接收
``user_id`` 与 ``repo``，因此每个接口都先拆键再调用，响应里回显调用方传入的
``scope`` 与 ``repo``。
"""

from __future__ import annotations

from contextlib import closing
from pathlib import Path
from typing import Any, cast

from fastapi import APIRouter, Depends, Query

from dmsa.console.app_state import AppState
from dmsa.console.serializers import jsonable
from dmsa.console.services.memory_service import _optional_rows, _tables
from dmsa.console.services.scope_utils import split_scope_key
from dmsa.errors import ConsoleError
from dmsa.inspect.memory_browser_data import _connect_readonly
from dmsa.mcp_server.coding_governance import (
    conflicts_payload,
    effectiveness_payload,
    governance_report,
)
from dmsa.mcp_server.coding_tool_schemas_ext import CONFLICT_STATUSES
from dmsa.mcp_server.coding_tools import ConflictArgs
from dmsa.memory import scope_key

MAX_SCOPE_LENGTH = 200
MAX_PROCEDURES = 200
MAX_CONFLICTS = 50
DEFAULT_TRUST_FLOOR = 0.1
DEFAULT_MIN_AGE_DAYS = 30


def _has_table(path: Path, table: str) -> bool:
    """判断可选表是否存在；旧库缺表时按空处理。"""
    with closing(_connect_readonly(path)) as db:
        return table in _tables(db)


def _procedure_rows(path: Path, scope: str, limit: int) -> list[dict[str, Any]]:
    """只读列出 scope 内已沉淀的流程；缺表时返回空列表。"""
    with closing(_connect_readonly(path)) as db:
        return _optional_rows(
            db,
            _tables(db),
            "procedures",
            "SELECT id, request_id, title, steps, preconditions, verification, trigger_terms, "
            "paths, outcome, created_at FROM procedures WHERE user_id=? "
            "ORDER BY created_at DESC, id LIMIT ?",
            (scope, limit),
        )


def build_router(state: AppState) -> APIRouter:
    """构造治理只读路由。"""
    router = APIRouter(tags=["governance"], dependencies=[Depends(state.security.read)])

    @router.get("/governance/trust")
    def get_trust(
        scope: str = Query(min_length=1, max_length=MAX_SCOPE_LENGTH), repo: str = ""
    ) -> dict[str, Any]:
        """返回 scope 内全部条目的信任度与观测计数。"""
        user_id, inner_repo = split_scope_key(scope, repo)
        with state.lock:
            report = governance_report(
                state.memory(),
                user_id,
                repo=inner_repo,
                forget=False,
                floor=DEFAULT_TRUST_FLOOR,
                min_age_days=DEFAULT_MIN_AGE_DAYS,
            )
        report["scope"], report["repo"] = scope, repo
        return cast(dict[str, Any], jsonable(report))

    @router.get("/governance/effectiveness")
    def get_effectiveness(
        scope: str = Query(min_length=1, max_length=MAX_SCOPE_LENGTH),
    ) -> dict[str, Any]:
        """返回记忆有效性度量；没有真实样本时各项如实留空。"""
        user_id, _repo = split_scope_key(scope)
        with state.lock:
            payload = effectiveness_payload(state.memory(), user_id)
        payload["scope"] = scope
        return cast(dict[str, Any], jsonable(payload))

    @router.get("/conflicts")
    def list_conflicts(
        scope: str = Query(min_length=1, max_length=MAX_SCOPE_LENGTH),
        repo: str = "",
        status: str = "",
        limit: int = Query(default=20, ge=1, le=MAX_CONFLICTS),
    ) -> dict[str, Any]:
        """列出跨作者写冲突；缺表时返回空列表。"""
        if status and status not in CONFLICT_STATUSES:
            raise ConsoleError("status must be a registered conflict status")
        user_id, inner_repo = split_scope_key(scope, repo)
        if not _has_table(state.database, "write_conflicts"):
            return {"scope": scope, "repo": repo, "conflicts": []}
        args = ConflictArgs(
            action="list",
            conflict_id="",
            resolution="",
            status=status,
            limit=limit,
            repo=inner_repo,
        )
        with state.lock:
            payload = conflicts_payload(state.memory(), user_id, args)
        payload["scope"], payload["repo"] = scope, repo
        return cast(dict[str, Any], jsonable(payload))

    @router.get("/procedures")
    def list_procedures(
        scope: str = Query(min_length=1, max_length=MAX_SCOPE_LENGTH),
        repo: str = "",
        limit: int = Query(default=50, ge=1, le=MAX_PROCEDURES),
    ) -> dict[str, Any]:
        """列出 scope 内已沉淀的流程；缺表时返回空列表。"""
        user_id, inner_repo = split_scope_key(scope, repo)
        rows = _procedure_rows(state.database, scope_key(user_id, inner_repo), limit)
        return {"scope": scope, "repo": repo, "procedures": rows}

    @router.get("/consolidations")
    def list_consolidations(
        scope: str = Query(min_length=1, max_length=MAX_SCOPE_LENGTH), repo: str = ""
    ) -> dict[str, Any]:
        """列出作用域内的合并记录；缺表时返回空列表。"""
        user_id, inner_repo = split_scope_key(scope, repo)
        if not _has_table(state.database, "memory_consolidations"):
            return {"scope": scope, "repo": repo, "consolidations": []}
        with state.lock:
            records = state.memory().consolidation_records(user_id, inner_repo)
        return {
            "scope": scope,
            "repo": repo,
            "consolidations": [item.to_dict() for item in records],
        }

    @router.get("/transfers")
    def list_transfers(
        scope: str = Query(min_length=1, max_length=MAX_SCOPE_LENGTH), repo: str = ""
    ) -> dict[str, Any]:
        """列出作用域作为目标时的迁移记录；缺表时返回空列表。"""
        user_id, inner_repo = split_scope_key(scope, repo)
        if not _has_table(state.database, "memory_transfers"):
            return {"scope": scope, "repo": repo, "transfers": []}
        with state.lock:
            records = state.memory().transfer_records(user_id, inner_repo)
        return {"scope": scope, "repo": repo, "transfers": [item.to_dict() for item in records]}

    return router
