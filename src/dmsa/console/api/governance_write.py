"""治理写接口：遗忘、恢复、仲裁、流程、合并、迁移、写入、导入、删除、重建索引与快照。

全部接口都挂在 ``state.security.write`` 之下：未显式开启 ``--allow-writes`` 时
一律 403。载荷构造复用 stdio MCP 已有实现，校验错误按既有映射返回 422 / 409。
``scope`` 允许是 ``/api/facets`` 给出的 ``user#repo`` 分区键：调用记忆层之前统一
拆键，响应里的 ``scope`` 与 ``repo`` 一律回显调用方传入的原值。
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any, cast

from fastapi import APIRouter, Depends
from pydantic import ValidationError

from dmsa.console.api.governance_write_models import (
    ConsolidateRequest,
    ForgetRequest,
    ImportRequest,
    MemoryRequest,
    ProcedureRequest,
    ReindexRequest,
    ResolveRequest,
    RestoreRequest,
    ScopeDeleteRequest,
    ScopeRequest,
    SnapshotRequest,
    TransferRequest,
)
from dmsa.console.app_state import AppState
from dmsa.console.path_guard import resolve_within
from dmsa.console.serializers import jsonable, redact_path
from dmsa.console.services.scope_utils import split_scope_key
from dmsa.errors import ConsoleError, DMSAError
from dmsa.mcp_server.coding_consolidation import (
    ConsolidateArgs,
    TransferArgs,
    consolidate_payload,
    transfer_payload,
)
from dmsa.mcp_server.coding_evidence import procedure_payload, record_payload
from dmsa.mcp_server.coding_governance import conflicts_payload, governance_report
from dmsa.mcp_server.coding_tool_schemas_ext import CONFLICT_RESOLUTIONS
from dmsa.mcp_server.coding_tools import ConflictArgs, ProcedureArgs, RecordArgs
from dmsa.memory import SourceMessage
from dmsa.observability import get_logger

_logger = get_logger("dmsa.console.api.governance_write")

MAX_IMPORT_RECORDS = 500
MAX_IMPORT_FAILURES = 20


def _import_records(body: ImportRequest) -> tuple[list[MemoryRequest], list[str]]:
    """把 records 或 jsonl 解析成记录列表，并收集无法解析的行。"""
    if body.records is not None:
        return list(body.records), []
    if not body.jsonl:
        raise ConsoleError("records or jsonl is required")
    records: list[MemoryRequest] = []
    failures: list[str] = []
    for number, line in enumerate(body.jsonl.splitlines(), 1):
        if not line.strip():
            continue
        try:
            parsed = json.loads(line)
        except json.JSONDecodeError as exc:
            failures.append(f"line {number}: {type(exc).__name__}")
            continue
        if not isinstance(parsed, dict):
            failures.append(f"line {number}: not a JSON object")
            continue
        try:
            records.append(MemoryRequest(**parsed))
        except ValidationError as exc:
            failures.append(f"line {number}: {exc.error_count()} invalid fields")
    return records, failures


def _echo(payload: dict[str, Any], body: ScopeRequest) -> dict[str, Any]:
    """把载荷里的作用域换回调用方传入的原值，避免把拆开后的 user_id 当成 scope。"""
    payload["scope"], payload["repo"] = body.scope, body.repo
    return cast(dict[str, Any], jsonable(payload))


def build_router(state: AppState) -> APIRouter:
    """构造治理写路由。"""
    router = APIRouter(tags=["governance"], dependencies=[Depends(state.security.write)])

    @router.post("/governance/forget")
    def forget(body: ForgetRequest) -> dict[str, Any]:
        """淘汰长期未使用且信任度低于阈值的条目。"""
        user_id, repo = split_scope_key(body.scope, body.repo)
        with state.lock:
            report = governance_report(
                state.memory(),
                user_id,
                repo=repo,
                forget=True,
                floor=body.floor,
                min_age_days=body.min_age_days,
            )
        return {
            "scope": body.scope,
            "repo": body.repo,
            "count": report["count"],
            "evicted": report["evicted"],
        }

    @router.post("/governance/restore")
    def restore(body: RestoreRequest) -> dict[str, Any]:
        """取消若干条目的淘汰标记，让它们重新参与检索。"""
        user_id, repo = split_scope_key(body.scope, body.repo)
        with state.lock:
            restored = state.memory().governance.restore(user_id, body.chunk_ids, repo)
        return {"scope": body.scope, "repo": body.repo, "restored": restored}

    @router.post("/conflicts/resolve")
    def resolve(body: ResolveRequest) -> dict[str, Any]:
        """按结论仲裁一条写冲突，并把结论写回双方条目的信任计数。"""
        if body.resolution not in CONFLICT_RESOLUTIONS:
            raise ConsoleError("resolution must be a registered conflict resolution")
        user_id, repo = split_scope_key(body.scope, body.repo)
        args = ConflictArgs(
            action="resolve",
            conflict_id=body.conflict_id,
            resolution=body.resolution,
            status="",
            limit=20,
            repo=repo,
        )
        with state.lock:
            payload = conflicts_payload(state.memory(), user_id, args)
        return _echo(payload, body)

    @router.post("/procedures")
    def create_procedure(body: ProcedureRequest) -> dict[str, Any]:
        """从含显式有序步骤的正文沉淀一条可复用流程。"""
        user_id, repo = split_scope_key(body.scope, body.repo)
        args = ProcedureArgs(
            action="record",
            request_id=body.request_id,
            session_id=body.session_id,
            content=body.content,
            query="",
            top_k=3,
            repo=repo,
        )
        with state.lock:
            payload = procedure_payload(state.memory(), user_id, args)
        return _echo(payload, body)

    @router.post("/consolidate")
    def consolidate(body: ConsolidateRequest) -> dict[str, Any]:
        """把同一作用域里重复出现的经验合并成一条通用规则。"""
        user_id, repo = split_scope_key(body.scope, body.repo)
        args = ConsolidateArgs(repo=repo, min_group=body.min_group, limit=body.limit)
        with state.lock:
            payload = consolidate_payload(state.memory(), user_id, args)
        return _echo(payload, body)

    @router.post("/transfer")
    def transfer(body: TransferRequest) -> dict[str, Any]:
        """把可复用的通用规则从来源仓库迁移到目标仓库。"""
        if body.source_repo == body.target_repo:
            raise ConsoleError("source_repo and target_repo must differ")
        user_id, _repo = split_scope_key(body.scope, body.repo)
        args = TransferArgs(
            source_repo=body.source_repo, target_repo=body.target_repo, limit=body.limit
        )
        with state.lock:
            payload = transfer_payload(state.memory(), user_id, args)
        return _echo(payload, body)

    @router.post("/memories")
    def create_memory(body: MemoryRequest) -> dict[str, Any]:
        """写入一条经验并回报写入门控的判定。"""
        user_id, repo = split_scope_key(body.scope, body.repo)
        args = RecordArgs(
            request_id=body.request_id,
            session_id=body.session_id,
            content=body.content,
            author=body.author,
            repo=repo,
        )
        with state.lock:
            payload = record_payload(state.memory(), user_id, args)
        return _echo(payload, body)

    @router.post("/memories/import")
    def import_memories(body: ImportRequest) -> dict[str, Any]:
        """批量写入经验：单次上限 500 条，逐条回报导入、跳过与失败计数。"""
        records, failures = _import_records(body)
        if len(records) + len(failures) > MAX_IMPORT_RECORDS:
            raise ConsoleError(f"import is limited to {MAX_IMPORT_RECORDS} records per request")
        imported = 0
        skipped = 0
        with state.lock:
            memory = state.memory()
            for record in records:
                try:
                    user_id, repo = split_scope_key(record.scope, record.repo)
                    result = memory.add_guarded(
                        record.request_id,
                        user_id,
                        record.session_id,
                        [SourceMessage("assistant", record.content)],
                        repo=repo,
                        author=record.author,
                    )
                except (DMSAError, sqlite3.Error) as exc:
                    failures.append(f"{record.request_id}: {type(exc).__name__}")
                    _logger.warning(
                        "console import record failed",
                        request_id=record.request_id,
                        error_type=type(exc).__name__,
                    )
                    continue
                if result.decision.admitted:
                    imported += 1
                else:
                    skipped += 1
        return {
            "total": len(records) + len(failures),
            "imported": imported,
            "skipped": skipped,
            "errors": len(failures),
            "failures": failures[:MAX_IMPORT_FAILURES],
        }

    @router.post("/scope/delete")
    def delete_scope(body: ScopeDeleteRequest) -> dict[str, Any]:
        """删除作用域内全部来源与索引；confirm 必须等于 scope。"""
        if body.confirm != body.scope:
            raise ConsoleError("confirm must equal scope")
        user_id, repo = split_scope_key(body.scope, body.repo)
        with state.lock:
            state.memory().delete_scope(user_id, repo)
        _logger.warning("console scope deleted", scope=body.scope, repo=body.repo)
        return {"scope": body.scope, "repo": body.repo, "deleted": True}

    @router.post("/reindex")
    def reindex(body: ReindexRequest) -> dict[str, Any]:
        """补齐缺失向量，并把已存向量原样重发布到远端索引。"""
        user_id, repo = split_scope_key(body.scope, body.repo)
        with state.lock:
            report = state.memory().reindex_vectors(
                user_id,
                repo,
                max_chunks=body.max_chunks,
                embed_batch=body.embed_batch,
                publish_batch=body.publish_batch,
            )
        payload = {"scope": body.scope, "repo": body.repo, **report.to_dict()}
        return cast(dict[str, Any], jsonable(payload))

    @router.post("/snapshot")
    def snapshot(body: SnapshotRequest) -> dict[str, Any]:
        """生成并保存仓库符号快照；root 必须落在控制台仓库根之内。"""
        root = resolve_within(state.settings.repo_root, body.root)
        user_id, repo = split_scope_key(body.scope, body.repo)
        with state.lock:
            saved = state.memory().save_repo_snapshot(user_id, root, repo)
        return {
            "scope": body.scope,
            "repo": body.repo,
            "files": len(saved.files),
            "root": redact_path(state.settings.repo_root, root),
            "symbols": len(saved.symbols),
        }

    return router
