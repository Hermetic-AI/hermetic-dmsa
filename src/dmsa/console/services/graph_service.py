"""代码锚点、工程关系与记忆血缘的有界子图抽取（只读）。

控制台只展示有界子图：节点、边与单节点度数都有硬上限，超出部分按权重截断，
并在响应里如实标记 ``truncated``，避免一次请求把整库关系图倒给前端。
"""

from __future__ import annotations

import sqlite3
from collections import Counter
from contextlib import closing
from pathlib import Path
from typing import Any

from dmsa.console.services.memory_service import _tables
from dmsa.errors import ConsoleError
from dmsa.inspect.memory_browser_data import _connect_readonly

MAX_NODES = 300
MAX_EDGES = 900
MAX_DEPTH = 3
MAX_DEGREE = 40
SEED_LIMIT = 40
EXPAND_LIMIT = 120
EDGE_SCAN_LIMIT = 400

CHUNK_KIND = "chunk"
RELATION_KINDS = {"defines_symbol": "symbol", "touches_file": "file", "validates_test": "test"}
ANCHOR_KINDS = {
    "defines": "symbol",
    "test": "test",
    "modifies": "file",
    "mentions": "file",
    "frame": "file",
}

# (source, target, relation, weight, scope, origin)
Edge = tuple[str, str, str, int, str, str]
EdgeKey = tuple[str, str, str]


def _node_id(kind: str, label: str) -> str:
    """返回带种类前缀的稳定节点 ID。"""
    return f"{kind}:{label}"


def _chunk_node(chunk_id: str) -> str:
    """返回切片节点 ID。"""
    return _node_id(CHUNK_KIND, chunk_id)


def _seeds(db: sqlite3.Connection, scope: str, root: str) -> list[tuple[str, str]]:
    """返回子图起点：指定 root 时只有它，否则取最近的若干切片。"""
    if root:
        row = db.execute("SELECT id, user_id FROM chunks WHERE id=?", (root,)).fetchone()
        if row is None:
            raise ConsoleError("unknown root chunk id")
        return [(str(row["id"]), str(row["user_id"]))]
    where = " WHERE user_id=?" if scope else ""
    rows = db.execute(
        "SELECT id, user_id FROM chunks" + where + " ORDER BY rowid DESC LIMIT ?",
        (*((scope,) if scope else ()), SEED_LIMIT),
    ).fetchall()
    return [(str(row["id"]), str(row["user_id"])) for row in rows]


def _relation_edges(
    db: sqlite3.Connection, present: set[str], scope: str, chunk_ids: list[str]
) -> list[Edge]:
    """读取切片到工程关系目标的边。"""
    if "code_relations" not in present or not chunk_ids:
        return []
    placeholders = ",".join("?" for _ in chunk_ids)
    where = "user_id=? AND " if scope else ""
    rows = db.execute(
        "SELECT user_id, chunk_id, rel_type, target, COUNT(*) AS weight FROM code_relations WHERE "
        + where
        + f"chunk_id IN ({placeholders}) "
        "GROUP BY user_id, chunk_id, rel_type, target ORDER BY weight DESC, chunk_id LIMIT ?",
        (*((scope,) if scope else ()), *chunk_ids, EDGE_SCAN_LIMIT),
    ).fetchall()
    return [
        (
            _chunk_node(str(row["chunk_id"])),
            _node_id(RELATION_KINDS.get(str(row["rel_type"]), "symbol"), str(row["target"])),
            str(row["rel_type"]),
            int(row["weight"]),
            str(row["user_id"]),
            "relation",
        )
        for row in rows
    ]


def _anchor_edges(
    db: sqlite3.Connection, present: set[str], scope: str, chunk_ids: list[str]
) -> list[Edge]:
    """读取切片到代码锚点的边；同一切片同类锚点合并成一条带权边。"""
    if "code_anchors" not in present or not chunk_ids:
        return []
    placeholders = ",".join("?" for _ in chunk_ids)
    where = "user_id=? AND " if scope else ""
    rows = db.execute(
        "SELECT user_id, chunk_id, path, symbol, kind, COUNT(*) AS weight FROM code_anchors WHERE "
        + where
        + f"chunk_id IN ({placeholders}) "
        "GROUP BY user_id, chunk_id, path, symbol, kind ORDER BY weight DESC, chunk_id LIMIT ?",
        (*((scope,) if scope else ()), *chunk_ids, EDGE_SCAN_LIMIT),
    ).fetchall()
    edges: list[Edge] = []
    for row in rows:
        relation = str(row["kind"]).partition(":")[0]
        symbol = str(row["symbol"])
        label = symbol or str(row["path"])
        if not label:
            continue
        kind = ANCHOR_KINDS.get(relation, "symbol") if symbol else "file"
        edges.append(
            (
                _chunk_node(str(row["chunk_id"])),
                _node_id(kind, label),
                relation,
                int(row["weight"]),
                str(row["user_id"]),
                "anchor",
            )
        )
    return edges


def _lineage_edges(
    db: sqlite3.Connection, present: set[str], scope: str, chunk_ids: list[str]
) -> list[Edge]:
    """读取切片之间的血缘边。"""
    if "memory_lineage" not in present or not chunk_ids:
        return []
    placeholders = ",".join("?" for _ in chunk_ids)
    where = "user_id=? AND " if scope else ""
    rows = db.execute(
        "SELECT user_id, source_id, target_id, relation FROM memory_lineage WHERE "
        + where
        + f"(source_id IN ({placeholders}) OR target_id IN ({placeholders})) "
        "ORDER BY created_at DESC LIMIT ?",
        (*((scope,) if scope else ()), *chunk_ids, *chunk_ids, EDGE_SCAN_LIMIT),
    ).fetchall()
    return [
        (
            _chunk_node(str(row["source_id"])),
            _chunk_node(str(row["target_id"])),
            str(row["relation"]),
            1,
            str(row["user_id"]),
            "lineage",
        )
        for row in rows
    ]


def _neighbors(
    db: sqlite3.Connection, present: set[str], scope: str, chunk_ids: list[str]
) -> list[tuple[str, str]]:
    """返回与给定切片共享关系目标的其它切片，用于多跳扩展。"""
    if "code_relations" not in present or not chunk_ids:
        return []
    placeholders = ",".join("?" for _ in chunk_ids)
    where = " AND r1.user_id=?" if scope else ""
    rows = db.execute(
        "SELECT DISTINCT r2.chunk_id, r2.user_id FROM code_relations r1 "
        "JOIN code_relations r2 ON r2.target=r1.target AND r2.user_id=r1.user_id "
        f"WHERE r1.chunk_id IN ({placeholders}) AND r2.chunk_id NOT IN ({placeholders})"
        + where
        + " ORDER BY r2.chunk_id LIMIT ?",
        (*chunk_ids, *chunk_ids, *((scope,) if scope else ()), EXPAND_LIMIT),
    ).fetchall()
    return [(str(row["chunk_id"]), str(row["user_id"])) for row in rows]


def _labels(db: sqlite3.Connection, node_ids: list[str]) -> dict[str, str]:
    """为保留的节点生成可读标签：切片取正文预览，其余取原始标识。"""
    labels = {node_id: node_id.partition(":")[2] for node_id in node_ids}
    prefix = f"{CHUNK_KIND}:"
    chunk_ids = [node_id[len(prefix) :] for node_id in node_ids if node_id.startswith(prefix)]
    if not chunk_ids:
        return labels
    placeholders = ",".join("?" for _ in chunk_ids)
    for row in db.execute(
        f"SELECT id, substr(text, 1, 120) AS preview FROM chunks WHERE id IN ({placeholders})",
        tuple(chunk_ids),
    ):
        labels[_chunk_node(str(row["id"]))] = " ".join(str(row["preview"]).split())
    return labels


def _select(
    node_scope: dict[str, str],
    weights: dict[EdgeKey, int],
    priority: set[str],
    limit: int,
) -> tuple[list[str], list[tuple[str, str, str, int]], bool]:
    """按权重与度数截断，返回保留的节点、边与截断标记。"""
    incident: Counter[str] = Counter()
    for (source, target, _relation), weight in weights.items():
        incident[source] += weight
        incident[target] += weight
    ordered = sorted(node_scope, key=lambda node: (node not in priority, -incident[node], node))
    kept = ordered[: min(limit, MAX_NODES)]
    kept_set = set(kept)
    truncated = len(ordered) > len(kept)
    edges: list[tuple[str, str, str, int]] = []
    per_source: Counter[str] = Counter()
    for (source, target, relation), weight in sorted(
        weights.items(), key=lambda item: (-item[1], item[0])
    ):
        if source not in kept_set or target not in kept_set:
            truncated = True
            continue
        if per_source[source] >= MAX_DEGREE or len(edges) >= MAX_EDGES:
            truncated = True
            continue
        per_source[source] += 1
        edges.append((source, target, relation, weight))
    return kept, edges, truncated


def subgraph(
    path: Path, *, scope: str = "", root: str = "", depth: int = 1, limit: int = 120
) -> dict[str, Any]:
    """抽取有界子图：节点、边、截断标记与计数。

    ``depth`` 控制从起点出发沿共享关系目标扩展的跳数，``limit`` 与硬上限共同
    约束节点规模；任何被丢弃的节点或边都会让 ``truncated`` 变成 True。
    """
    if type(depth) is not int or not 1 <= depth <= MAX_DEPTH:
        raise ConsoleError(f"depth must be an integer between 1 and {MAX_DEPTH}")
    if type(limit) is not int or not 1 <= limit <= MAX_NODES:
        raise ConsoleError(f"limit must be an integer between 1 and {MAX_NODES}")
    with closing(_connect_readonly(path)) as db:
        present = _tables(db)
        seeds = _seeds(db, scope, root)
        node_scope = {_chunk_node(chunk_id): value for chunk_id, value in seeds}
        weights: dict[EdgeKey, int] = {}
        origins: dict[EdgeKey, str] = {}
        frontier = [chunk_id for chunk_id, _ in seeds]
        visited: set[str] = set()
        for hop in range(depth):
            batch = [chunk_id for chunk_id in frontier if chunk_id not in visited]
            visited.update(batch)
            found = [
                *_relation_edges(db, present, scope, batch),
                *_anchor_edges(db, present, scope, batch),
                *_lineage_edges(db, present, scope, batch),
            ]
            for source, target, relation, weight, edge_scope, origin in found:
                key: EdgeKey = (source, target, relation)
                weights[key] = weights.get(key, 0) + weight
                origins.setdefault(key, origin)
                node_scope.setdefault(source, edge_scope)
                node_scope.setdefault(target, edge_scope)
            if hop + 1 >= depth:
                break
            frontier = [chunk_id for chunk_id, _ in _neighbors(db, present, scope, batch)]
        priority = {_chunk_node(chunk_id) for chunk_id, _ in seeds}
        kept, edges, truncated = _select(node_scope, weights, priority, limit)
        labels = _labels(db, kept)
    degree: Counter[str] = Counter()
    for source, target, _relation, _weight in edges:
        degree[source] += 1
        degree[target] += 1
    nodes = [
        {
            "id": node_id,
            "kind": node_id.partition(":")[0],
            "label": labels.get(node_id, node_id),
            "scope": node_scope.get(node_id, ""),
            "degree": int(degree[node_id]),
        }
        for node_id in sorted(kept, key=lambda item: (-degree[item], item))
    ]
    edge_items = [
        {"source": source, "target": target, "relation": relation, "weight": weight}
        for source, target, relation, weight in edges
    ]
    lineage = sum(
        1
        for source, target, relation, _w in edges
        if origins.get((source, target, relation)) == "lineage"
    )
    return {
        "nodes": nodes,
        "edges": edge_items,
        "truncated": truncated,
        "counts": {
            "nodes": len(nodes),
            "edges": len(edge_items),
            "chunks": sum(1 for node in nodes if node["kind"] == CHUNK_KIND),
            "targets": sum(1 for node in nodes if node["kind"] != CHUNK_KIND),
            "lineage": lineage,
        },
    }
