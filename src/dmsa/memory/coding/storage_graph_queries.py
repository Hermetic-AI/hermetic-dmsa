"""Coding memory 的向量复用、消息前缀与 lineage 边批量读取。"""

from __future__ import annotations

import sqlite3
from collections.abc import Sequence

from dmsa.memory.coding.vector_codec import decode_vector

# 单次哈希查询的参数上限, 避免大批量写入时触碰 SQLite 变量数限制。
_HASH_QUERY_BATCH = 400


def vectors_by_ids(
    db: sqlite3.Connection, user_id: str, ids: Sequence[str]
) -> dict[str, tuple[float, ...]]:
    """按同 scope 稳定 ID 读取已存向量, 供稠密通道复算相似度."""
    if not ids:
        return {}
    placeholders = ",".join("?" for _ in ids)
    rows = db.execute(
        f"SELECT chunk_id, vector FROM vectors WHERE user_id=? AND chunk_id IN ({placeholders})",
        (user_id, *ids),
    ).fetchall()
    result: dict[str, tuple[float, ...]] = {}
    for row in rows:
        try:
            result[str(row["chunk_id"])] = decode_vector(row["vector"])
        except (TypeError, ValueError):
            continue
    return result


def cached_vectors(
    db: sqlite3.Connection, fingerprint: str, hashes: Sequence[str]
) -> dict[str, tuple[float, ...]]:
    """按内容哈希读取同模型下已算好的向量, 供写入侧直接复用.

    同一段正文在同一模型下的向量必然相同, 因此跨作用域复用不改变检索结果,
    只省掉重复的嵌入调用。
    """
    if not hashes:
        return {}
    unique = tuple(dict.fromkeys(hashes))
    result: dict[str, tuple[float, ...]] = {}
    for offset in range(0, len(unique), _HASH_QUERY_BATCH):
        batch = unique[offset : offset + _HASH_QUERY_BATCH]
        placeholders = ",".join("?" for _ in batch)
        rows = db.execute(
            f"SELECT text_hash, vector FROM vectors WHERE fingerprint=? "
            f"AND text_hash IN ({placeholders})",
            (fingerprint, *batch),
        ).fetchall()
        for row in rows:
            digest = str(row["text_hash"])
            if digest in result:
                continue
            try:
                result[digest] = decode_vector(row["vector"])
            except (TypeError, ValueError):
                continue
    return result


def message_prefixes(
    db: sqlite3.Connection, user_id: str, message_ids: Sequence[str]
) -> dict[str, str]:
    """读取指定来源消息正文的前缀, 用于判断整条消息的形态.

    只取前缀而不是全文: 判定整文件写入只需要看开头, 避免把长正文搬进内存。
    """
    if not message_ids:
        return {}
    unique = tuple(dict.fromkeys(message_ids))
    placeholders = ",".join("?" for _ in unique)
    rows = db.execute(
        f"SELECT id, substr(content, 1, 64) AS head FROM messages "
        f"WHERE user_id=? AND id IN ({placeholders})",
        (user_id, *unique),
    ).fetchall()
    return {str(row["id"]): str(row["head"]) for row in rows}


def lineage_targets(
    db: sqlite3.Connection,
    user_id: str,
    source_ids: tuple[str, ...],
    relation: str,
) -> dict[str, tuple[str, ...]]:
    """按 source_id 批量读取某种 lineage 边的后继."""
    result: dict[str, list[str]] = {}
    values = tuple(dict.fromkeys(source_ids))
    for offset in range(0, len(values), _HASH_QUERY_BATCH):
        batch = values[offset : offset + _HASH_QUERY_BATCH]
        placeholders = ",".join("?" for _ in batch)
        rows = db.execute(
            f"SELECT source_id, target_id FROM memory_lineage "
            f"WHERE user_id=? AND relation=? AND source_id IN ({placeholders})",
            (user_id, relation, *batch),
        ).fetchall()
        for row in rows:
            result.setdefault(str(row["source_id"]), []).append(str(row["target_id"]))
    return {key: tuple(dict.fromkeys(items)) for key, items in result.items()}


def lineage_sources(
    db: sqlite3.Connection,
    user_id: str,
    target_ids: tuple[str, ...],
    relation: str,
) -> dict[str, tuple[str, ...]]:
    """按 target_id 批量读取某种 lineage 边的前驱."""
    result: dict[str, list[str]] = {}
    values = tuple(dict.fromkeys(target_ids))
    for offset in range(0, len(values), _HASH_QUERY_BATCH):
        batch = values[offset : offset + _HASH_QUERY_BATCH]
        placeholders = ",".join("?" for _ in batch)
        rows = db.execute(
            f"SELECT source_id, target_id FROM memory_lineage "
            f"WHERE user_id=? AND relation=? AND target_id IN ({placeholders})",
            (user_id, relation, *batch),
        ).fetchall()
        for row in rows:
            result.setdefault(str(row["target_id"]), []).append(str(row["source_id"]))
    return {key: tuple(dict.fromkeys(items)) for key, items in result.items()}


def neighbors(
    db: sqlite3.Connection, user_id: str, chunk_id: str, window: int
) -> list[sqlite3.Row]:
    """读取同 request/session/message 的有限相邻切片."""
    if window <= 0:
        return []
    hit = db.execute(
        "SELECT request_id, session_id, message_id, ordinal FROM chunks WHERE user_id=? AND id=?",
        (user_id, chunk_id),
    ).fetchone()
    if not hit:
        return []
    ordinal = int(hit["ordinal"])
    return list(
        db.execute(
            "SELECT * FROM chunks WHERE user_id=? AND request_id=? "
            "AND session_id=? AND message_id=? AND ordinal BETWEEN ? AND ? "
            "ORDER BY ordinal, id",
            (
                user_id,
                hit["request_id"],
                hit["session_id"],
                hit["message_id"],
                ordinal - window,
                ordinal + window,
            ),
        )
    )
