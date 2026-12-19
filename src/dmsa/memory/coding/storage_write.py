"""请求发布: 原文、切片、向量、经验卡与 revision 的事务写入."""

from __future__ import annotations

import sqlite3
import time
from collections.abc import Iterable
from typing import Any

from dmsa.memory.adapters.code import FAIL
from dmsa.memory.adapters.dispatch import PREFIX as DISPATCH_PREFIX
from dmsa.memory.adapters.invariant import PREFIX as INVARIANT_PREFIX
from dmsa.memory.adapters.invariant_examples import PREFIX as EXAMPLES_PREFIX
from dmsa.memory.adapters.media import store_event
from dmsa.memory.adapters.python_calls import bindings
from dmsa.memory.adapters.test_contracts import index_contracts
from dmsa.memory.adapters.text import index_fact
from dmsa.memory.coding.anchor_store import insert_anchors, insert_relations, insert_structure
from dmsa.memory.coding.code_structure import extract_structure
from dmsa.memory.coding.dispatch_store import index_dispatch
from dmsa.memory.coding.extraction import PASS_RE, Chunk
from dmsa.memory.coding.ids import chunk_id, message_id
from dmsa.memory.coding.models import (
    CodingMemoryConflictError,
    SourceMessage,
)
from dmsa.memory.coding.schema import scope_token
from dmsa.memory.coding.scope_store import index_claims
from dmsa.memory.coding.teams import record_author, register_conflict
from dmsa.memory.coding.trust_store import ensure_stats
from dmsa.memory.coding.vector_codec import encode_vector, text_hash
from dmsa.memory.kernel.observations import index_message
from dmsa.memory.kernel.provenance import publish_episode
from dmsa.memory.kernel.source_span import bound_digest


def existing_revision(
    db: sqlite3.Connection, request_id: str, user_id: str, payload_hash: str
) -> int | None:
    """幂等预检; 内容冲突时显式报错."""
    row = db.execute(
        "SELECT payload_hash, revision FROM requests WHERE user_id=? AND request_id=?",
        (user_id, request_id),
    ).fetchone()
    if row is None:
        return None
    if row["payload_hash"] != payload_hash:
        raise CodingMemoryConflictError("idempotency key payload conflict")
    return int(row["revision"])


def publish_request(
    db: sqlite3.Connection,
    user_id: str,
    request_id: str,
    session_id: str,
    digest: str,
    messages: tuple[SourceMessage, ...],
    chunks: Iterable[Chunk],
    vectors: list[tuple[float, ...]],
    fingerprint: str | None,
    *,
    prepared: dict[str, list[list[Any]]] | None = None,
    author: str = "",
    rival: tuple[str, float] | None = None,
) -> int:
    """在已开启的事务内发布 request、原文、切片、向量、经验卡和 revision.

    ``author`` 记录本次写入的作者, 供团队作用域判定写冲突;
    ``rival`` 是门控判定的对手切片与相似度, 非空时在同一个事务里登记冲突.
    """
    old = existing_revision(db, request_id, user_id, digest)
    if old is not None:
        return old
    row = db.execute("SELECT revision FROM corpus WHERE user_id=?", (user_id,)).fetchone()
    epoch = db.execute("SELECT epoch FROM scope_epochs WHERE user_id=?", (user_id,)).fetchone()
    revision = max(int(row[0]) if row else 0, int(epoch[0]) if epoch else 0) + 1
    db.execute(
        "INSERT INTO requests VALUES(?,?,?,?,?)",
        (user_id, request_id, session_id, digest, revision),
    )
    created_at = next((m.timestamp for m in messages if m.timestamp is not None), int(time.time()))
    for ordinal, message in enumerate(messages):
        mid = message_id(user_id, request_id, ordinal)
        db.execute(
            "INSERT INTO messages VALUES(?,?,?,?,?,?,?,?)",
            (
                mid,
                user_id,
                request_id,
                session_id,
                ordinal,
                message.role,
                message.timestamp,
                message.content,
            ),
        )
        if message.content.strip():
            db.execute(
                "INSERT INTO source_bindings VALUES(?,?,?,?,?,?)",
                (
                    user_id,
                    mid,
                    request_id,
                    session_id,
                    revision,
                    bound_digest(user_id, mid, revision, message.content),
                ),
            )
        index_fact(db, user_id, mid, revision, message)
        # 条件化局部更新: 断言与覆盖事件在同一事务内落库, 保证原子回滚.
        index_claims(db, user_id, mid, request_id, revision, message)
        index_message(db, user_id, session_id, mid, message.role, message.content, revision)
        if message.parts:
            store_event(db, user_id, mid, message.parts, prepared or {})
    written: list[tuple[str, str]] = []
    for chunk_index, chunk in enumerate(chunks):
        mid = message_id(user_id, request_id, chunk.message_index)
        cid = chunk_id(mid, chunk.start, chunk.end)
        message = messages[chunk.message_index]
        db.execute(
            "INSERT INTO chunks VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                cid,
                user_id,
                request_id,
                session_id,
                mid,
                chunk_index,
                chunk.start,
                chunk.end,
                message.role,
                chunk.outcome,
                " ".join(chunk.paths),
                " ".join(chunk.symbols),
                chunk.text,
                scope_token(user_id),
            ),
        )
        written.append((cid, chunk.text))
        record_author(db, user_id, cid, author)
        for term in {value.lower() for value in (*chunk.paths, *chunk.symbols)}:
            db.execute("INSERT INTO exact_terms VALUES(?,?,?)", (user_id, cid, term))
        ensure_stats(db, user_id, cid, revision=revision, created_at=created_at)
        if (
            message.role == "tool"
            and chunk.text.startswith((DISPATCH_PREFIX, INVARIANT_PREFIX, EXAMPLES_PREFIX))
            and chunk.text == message.content
        ):
            index_dispatch(db, user_id, cid, chunk.text, session_id)
        insert_anchors(db, user_id, cid, chunk.anchors)
        insert_relations(db, user_id, cid, chunk.anchors)
        insert_structure(db, user_id, cid, extract_structure(chunk.text))
        db.executemany(
            "INSERT OR IGNORE INTO code_relations VALUES(?,?,?,?)",
            ((user_id, cid, kind, target) for kind, target in bindings(chunk.text)),
        )
        if fingerprint is not None:
            vector = vectors[chunk_index]
            db.execute(
                "INSERT INTO vectors(chunk_id, user_id, fingerprint, dimension, vector, text_hash) "
                "VALUES(?,?,?,?,?,?)",
                (
                    cid,
                    user_id,
                    fingerprint,
                    len(vector),
                    encode_vector(vector),
                    text_hash(chunk.text),
                ),
            )
    for ordinal, message in enumerate(messages):
        if message.role == "tool":
            index_contracts(db, user_id, message_id(user_id, request_id, ordinal), message.content)
    db.execute(
        "INSERT INTO corpus VALUES(?,?) ON CONFLICT(user_id) "
        "DO UPDATE SET revision=excluded.revision",
        (user_id, revision),
    )
    db.execute(
        "INSERT INTO scope_epochs VALUES(?,?) ON CONFLICT(user_id) "
        "DO UPDATE SET epoch=excluded.epoch",
        (user_id, revision),
    )
    db.execute("UPDATE metadata SET value=CAST(value AS INTEGER)+1 WHERE key='corpus_generation'")
    if rival is not None:
        register_conflict(db, user_id, author, tuple(written), rival[0], rival[1])
    if any(PASS_RE.search(m.content) or FAIL.search(m.content) for m in messages):
        publish_episode(db, user_id, request_id, session_id, created_at)
    return revision


def delete_scope(db: sqlite3.Connection, user_id: str) -> None:
    """在调用方事务中清理所有用户索引。"""
    db.execute("BEGIN IMMEDIATE")
    row = db.execute("SELECT revision FROM corpus WHERE user_id=?", (user_id,)).fetchone()
    current = int(row[0]) if row else 0
    previous = db.execute("SELECT epoch FROM scope_epochs WHERE user_id=?", (user_id,)).fetchone()
    epoch = max(current, int(previous[0]) if previous else 0) + 1
    for table in (
        "chunks",
        "vectors",
        "exact_terms",
        "code_anchors",
        "code_relations",
        "test_contracts",
        "memory_lineage",
        "evidence_fields",
        "episode_versions",
        "temporal_facts",
        "fact_status",
        "fact_status_events",
        "observation_sources",
        "observation_status",
        "media_parts",
        "media_keys",
        "media_assets",
        "memory_stats",
        "memory_consolidations",
        "memory_transfers",
        "repo_snapshots",
        "procedures",
        "procedure_terms",
        "write_authors",
        "write_conflicts",
        "source_bindings",
        "messages",
        "requests",
        "corpus",
    ):
        db.execute(f"DELETE FROM {table} WHERE user_id=?", (user_id,))
    # 懒建表 (断言与覆盖事件、事实支撑、观测状态事件、规则核验): 从未用过的库可能还没有
    # 这些表, 探测后再删, 避免在打开的事务里触发 executescript 的隐式提交. 事件与账目
    # 必须随作用域一起清掉: 同一请求重新写入会得到同样的消息 ID, 留下的旧事件会套到新事实上。
    for table in (
        "scope_claims",
        "adaptive_events",
        "scope_overrides",
        "domain_fields",
        "domain_events",
        "fact_support",
        "observation_status_events",
        "rule_verification",
    ):
        if db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
        ).fetchone():
            db.execute(f"DELETE FROM {table} WHERE user_id=?", (user_id,))
    db.execute(
        "INSERT INTO scope_epochs VALUES(?,?) ON CONFLICT(user_id) "
        "DO UPDATE SET epoch=excluded.epoch",
        (user_id, epoch),
    )
    db.execute("UPDATE metadata SET value=CAST(value AS INTEGER)+1 WHERE key='corpus_generation'")
