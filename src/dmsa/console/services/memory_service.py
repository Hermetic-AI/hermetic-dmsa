"""只读分析查询：概览、时间线、facets 与切片详情。

分析类查询统一走 ``mode=ro`` 连接（复用 :mod:`dmsa.inspect.memory_browser_data`
的连接与记录组装逻辑），与进程内的可写 :class:`CodingMemory` 连接互不干扰。
"""

from __future__ import annotations

import sqlite3
from collections import Counter
from contextlib import closing
from pathlib import Path
from typing import Any

from dmsa.console.serializers import row_to_dict
from dmsa.errors import ConsoleError
from dmsa.inspect.memory_browser_data import (
    JOIN_BASE,
    SELECT_COLUMNS,
    _connect_readonly,
    _record,
    read_metadata,
    read_records,
)

OPTIONAL_TABLES = (
    "procedures",
    "procedure_terms",
    "write_conflicts",
    "memory_consolidations",
    "memory_transfers",
    "memory_lineage",
    "temporal_facts",
    "episode_versions",
    "evidence_fields",
    "memory_stats",
    "media_assets",
    "test_contracts",
    "code_anchors",
    "code_relations",
    "exact_terms",
    "repo_snapshots",
    "rsi_traces",
    "rsi_feedback",
    "rsi_events",
    "rsi_versions",
    "rsi_active",
    "rsi_task_results",
)
_BUCKETS = {"day": "%Y-%m-%d", "week": "%Y-W%W", "month": "%Y-%m"}
_FACET_SAMPLE = 2000


def _tables(db: sqlite3.Connection) -> set[str]:
    """返回库内已存在的表名集合。"""
    return {str(row[0]) for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def _table_counts(db: sqlite3.Connection, present: set[str]) -> dict[str, int]:
    """统计可选表的行数；不存在的表不出现，避免把旧库判成损坏。"""
    counts: dict[str, int] = {}
    for table in OPTIONAL_TABLES:
        if table in present:
            counts[table] = int(db.execute(f"SELECT count(*) FROM {table}").fetchone()[0])
    return counts


def _conflict_status(db: sqlite3.Connection, present: set[str]) -> dict[str, int]:
    """按状态统计写冲突。"""
    if "write_conflicts" not in present:
        return {}
    return {
        str(row[0]): int(row[1])
        for row in db.execute("SELECT status, count(*) FROM write_conflicts GROUP BY status")
    }


def _corpus_metadata(db: sqlite3.Connection) -> dict[str, Any]:
    """读取语料身份与代数；只回显指纹前缀。"""
    rows = {str(row[0]): str(row[1]) for row in db.execute("SELECT key, value FROM metadata")}
    corpus_id = rows.get("corpus_id", "")
    return {
        "corpus_id_prefix": corpus_id[:12],
        "corpus_generation": rows.get("corpus_generation", "0"),
        "scopes_with_revision": int(db.execute("SELECT count(*) FROM corpus").fetchone()[0]),
    }


def _vector_coverage(db: sqlite3.Connection) -> dict[str, Any]:
    """返回向量覆盖率与按 scope 的缺口。"""
    chunks = int(db.execute("SELECT count(*) FROM chunks").fetchone()[0])
    vectors = int(db.execute("SELECT count(*) FROM vectors").fetchone()[0])
    missing = [
        {"scope": str(row[0]), "chunks": int(row[1])}
        for row in db.execute(
            "SELECT c.user_id, count(*) FROM chunks c LEFT JOIN vectors v ON v.chunk_id=c.id "
            "WHERE v.chunk_id IS NULL GROUP BY c.user_id ORDER BY 2 DESC LIMIT 10"
        )
    ]
    return {
        "chunks": chunks,
        "vectors": vectors,
        "ratio": round(vectors / chunks, 4) if chunks else 0.0,
        "scopes_without_vectors": missing,
    }


def overview(path: Path) -> dict[str, Any]:
    """返回库级概览：计数、可选表、冲突、语料与向量覆盖。"""
    try:
        meta = read_metadata(path)
    except ValueError as exc:
        raise ConsoleError(str(exc)) from exc
    with closing(_connect_readonly(path)) as db:
        present = _tables(db)
        return {
            **meta,
            "tables": _table_counts(db, present),
            "conflicts": _conflict_status(db, present),
            "corpus": _corpus_metadata(db),
            "vector_coverage": _vector_coverage(db),
        }


def timeline(path: Path, bucket: str = "day", scope: str = "") -> list[dict[str, Any]]:
    """按天/周/月聚合切片、请求与会话数量。"""
    fmt = _BUCKETS.get(bucket)
    if fmt is None:
        raise ConsoleError("bucket must be day, week or month")
    where = " WHERE m.timestamp IS NOT NULL"
    values: tuple[Any, ...] = ()
    if scope:
        where += " AND c.user_id=?"
        values = (scope,)
    sql = (
        f"SELECT strftime('{fmt}', m.timestamp, 'unixepoch') AS bucket, count(c.id) AS chunks, "
        "count(DISTINCT c.request_id) AS requests, count(DISTINCT c.session_id) AS sessions "
        f"FROM chunks c JOIN messages m ON m.id=c.message_id{where} "
        "GROUP BY bucket ORDER BY bucket"
    )
    with closing(_connect_readonly(path)) as db:
        return [row_to_dict(row) for row in db.execute(sql, values)]


def facets(path: Path, limit: int = 40) -> dict[str, Any]:
    """返回筛选候选值：scope、角色、结果（含计数）、符号与路径。"""
    with closing(_connect_readonly(path)) as db:
        symbols: Counter[str] = Counter()
        paths: Counter[str] = Counter()
        for row in db.execute(
            f"SELECT symbols, paths FROM chunks ORDER BY rowid DESC LIMIT {_FACET_SAMPLE}"
        ):
            symbols.update(str(row[0]).split())
            paths.update(str(row[1]).split())
        scope_counts = _grouped(db, "user_id")
        role_counts = _grouped(db, "role")
        outcome_counts = _grouped(db, "outcome")
    return {
        "scopes": [item["name"] for item in scope_counts],
        "roles": [item["name"] for item in role_counts],
        "outcomes": [item["name"] for item in outcome_counts],
        "scope_counts": scope_counts,
        "role_counts": role_counts,
        "outcome_counts": outcome_counts,
        "symbols": [name for name, _ in symbols.most_common(limit)],
        "paths": [name for name, _ in paths.most_common(limit)],
    }


def _grouped(db: sqlite3.Connection, column: str) -> list[dict[str, Any]]:
    """按列聚合计数（降序），列名来自白名单。"""
    if column not in {"user_id", "role", "outcome"}:  # pragma: no cover - 防御
        raise ConsoleError("unsupported facet column")
    sql = (
        f"SELECT {column} AS name, count(*) AS count FROM chunks "
        f"GROUP BY {column} ORDER BY 2 DESC, 1"
    )
    rows = db.execute(sql)
    return [{"name": str(row["name"]), "count": int(row["count"])} for row in rows]


def records(path: Path, query: dict[str, list[str]]) -> dict[str, Any]:
    """复用浏览器筛选实现，并把扫描上限错误转换成控制台错误。"""
    try:
        return read_records(path, query)
    except ValueError as exc:
        raise ConsoleError(str(exc)) from exc


def chunk_detail(path: Path, chunk_id: str) -> dict[str, Any]:
    """返回单条切片的完整 provenance、证据字段、血缘与邻居。"""
    with closing(_connect_readonly(path)) as db:
        present = _tables(db)
        row = db.execute(
            f"SELECT {SELECT_COLUMNS} {JOIN_BASE} WHERE c.id=?", (chunk_id,)
        ).fetchone()
        if row is None:
            raise ConsoleError("unknown chunk id")
        record = _record(row)
        scope = record["scope"]
        record["evidence_fields"] = _optional_rows(
            db,
            present,
            "evidence_fields",
            "SELECT field, chunk, start, end FROM evidence_fields WHERE user_id=? AND chunk=?",
            (scope, chunk_id),
        )
        record["lineage"] = _optional_rows(
            db,
            present,
            "memory_lineage",
            "SELECT source_id, target_id, relation, created_at FROM memory_lineage "
            "WHERE user_id=? AND (source_id=? OR target_id=?) ORDER BY created_at DESC LIMIT 50",
            (scope, chunk_id, chunk_id),
        )
        record["stats"] = _optional_rows(
            db,
            present,
            "memory_stats",
            "SELECT retrieved, confirmed, contradicted, verified, evicted, first_revision, "
            "created_at, last_used, updated_at FROM memory_stats WHERE user_id=? AND chunk_id=?",
            (scope, chunk_id),
        )
        record["neighbors"] = [
            row_to_dict(item)
            for item in db.execute(
                "SELECT id, ordinal, start, end, role, substr(text, 1, 160) AS preview "
                "FROM chunks WHERE user_id=? AND message_id=? ORDER BY ordinal, start LIMIT 20",
                (scope, record["message_id"]),
            )
        ]
    return record


def _optional_rows(
    db: sqlite3.Connection,
    present: set[str],
    table: str,
    sql: str,
    values: tuple[Any, ...],
) -> list[dict[str, Any]]:
    """表存在时执行查询，否则返回空列表。"""
    if table not in present:
        return []
    return [row_to_dict(row) for row in db.execute(sql, values)]
