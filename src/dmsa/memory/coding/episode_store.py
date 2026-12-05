"""经验卡的会话级合并与入库."""

from __future__ import annotations

import sqlite3
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from dmsa.memory.coding.storage import CodingStore
    from dmsa.memory.coding.temporal import AsOf

from dmsa.memory.coding.episodes import EpisodeCard
from dmsa.memory.coding.schema import scope_token

EPISODE_ROLE = "episode"
# lineage 边类型是封闭集合; 与 PMD EdgeType 的 DERIVED_FROM 语义对齐, 但这里
# 存的是 chunk id 而不是 PMD 节点, 保持原文表为唯一事实来源。
REL_DERIVED_FROM = "DERIVED_FROM"
REL_SUPERSEDED_BY = "SUPERSEDED_BY"


def insert_episode(
    db: sqlite3.Connection,
    user_id: str,
    request_id: str,
    session_id: str,
    ordinal: int,
    card: EpisodeCard,
    chunk_key: str,
) -> str:
    """把经验卡写成独立证据切片并登记精确词项."""
    message_key = chunk_key + ".episode3"
    db.execute(
        "INSERT INTO chunks VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            chunk_key,
            user_id,
            request_id,
            session_id,
            message_key,
            ordinal,
            0,
            len(card.text),
            EPISODE_ROLE,
            card.outcome,
            " ".join(card.paths),
            " ".join(card.symbols),
            card.text,
            scope_token(user_id),
        ),
    )
    for term in {value.lower() for value in (*card.paths, *card.symbols)}:
        db.execute("INSERT INTO exact_terms VALUES(?,?,?)", (user_id, chunk_key, term))
    return chunk_key


def record_derivation(
    db: sqlite3.Connection,
    user_id: str,
    card_id: str,
    source_ids: tuple[str, ...],
    created_at: int,
) -> None:
    """登记经验卡到本次原文切片的派生边.

    只写元数据, 不复制原文; 派生边是后续"验证强度沿来源回传"的依据.
    """
    for source in source_ids:
        if source == card_id:
            continue
        db.execute(
            "INSERT OR IGNORE INTO memory_lineage VALUES(?,?,?,?,?)",
            (user_id, card_id, source, REL_DERIVED_FROM, created_at),
        )


def superseded_map(
    store: CodingStore, user_id: str, ids: tuple[str, ...], hops: int, as_of: AsOf | None = None
) -> dict[str, tuple[str, ...]]:
    """有限跳数地追踪后继经验卡, 返回每个原始候选的后继集合."""
    collected: dict[str, set[str]] = {}
    current = ids
    visited: set[str] = set(ids)
    for _ in range(hops):
        found = store.lineage_targets(user_id, current, REL_SUPERSEDED_BY)
        if as_of and found:
            targets = tuple({target for group in found.values() for target in group})
            visible = {r["id"] for r in store.rows_by_ids(user_id, targets, as_of)}
            found = {
                k: tuple(t for t in v if t in visible)
                for k, v in found.items()
                if visible.intersection(v)
            }
        if not found:
            break
        for source, targets in found.items():
            collected.setdefault(source, set()).update(targets)
        current = tuple(
            dict.fromkeys(
                target for targets in found.values() for target in targets if target not in visited
            )
        )
        visited.update(current)
        if not current:
            break
    return {key: tuple(sorted(values)) for key, values in collected.items()}
