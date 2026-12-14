"""以任一切片/经验卡为中心的 PMD 式双向 DAG 视图.

`[episode]` 经验卡与原文切片共用 ``memory_lineage`` 图: 派生边 DERIVED_FROM
(卡 → 来源切片)与取代边 SUPERSEDED_BY(旧卡 → 新卡)是封闭关系集, 语义与 PMD
EdgeType 对齐但不复制进 pmd 存储——原文表是唯一事实来源. 本模块只做确定性
遍历, 提供 PMD 的四个面: parents(派生来源) / children(派生卡) /
siblings(同源共派生) / versions(取代链, 旧→新), 不做语义推断.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from dmsa.errors import LineageNotFoundError
from dmsa.memory.coding.episode_store import REL_DERIVED_FROM, REL_SUPERSEDED_BY
from dmsa.memory.coding.models import CodingMemoryValidationError
from dmsa.memory.coding.search_flow import operation
from dmsa.memory.coding.temporal import AsOf

if TYPE_CHECKING:
    from dmsa.memory.coding.storage import CodingStore

DEFAULT_HOPS = 2
MAX_HOPS = 8
MAX_VIEW_NODES = 200


@dataclass(frozen=True, slots=True)
class DagView:
    """一个节点的 DAG 邻域: 四个面 + 视图内的具名边.

    Attributes:
        node: 中心节点 ID(切片或经验卡, 同一张表).
        parents: 派生来源链(沿 DERIVED_FROM 上溯, 旧证据在前).
        children: 派生卡链(沿 DERIVED_FROM 下行, 新卡在前).
        siblings: 与直接派生来源共派生的其它节点.
        versions: 取代链上的其它版本, 旧 → 新排列.
        edges: 视图内出现的 (source_id, relation, target_id) 三元组.
    """

    node: str
    parents: tuple[str, ...]
    children: tuple[str, ...]
    siblings: tuple[str, ...]
    versions: tuple[str, ...]
    edges: tuple[tuple[str, str, str], ...]


def _visible(
    store: CodingStore, user_id: str, ids: tuple[str, ...], as_of: AsOf | None
) -> set[str]:
    """按时序坐标过滤出当前可见的节点 ID."""
    if not ids:
        return set()
    return {str(row["id"]) for row in store.rows_by_ids(user_id, ids, as_of)}


def _traverse(
    store: CodingStore,
    user_id: str,
    root: str,
    relation: str,
    forward: bool,
    hops: int,
    as_of: AsOf | None,
) -> tuple[list[str], list[tuple[str, str, str]]]:
    """沿单一关系逐跳 BFS, 返回可达节点(遍历序)与经过的边.

    forward=True 从 source 走向 target(后继), 否则从 target 回溯 source(前驱);
    不可见节点既不进入结果也不继续扩展.
    """
    ordered: list[str] = []
    edges: list[tuple[str, str, str]] = []
    seen = {root}
    frontier = [root]
    for _ in range(hops):
        if not frontier or len(ordered) >= MAX_VIEW_NODES:
            break
        lookup = store.lineage_targets if forward else store.lineage_sources
        found = lookup(user_id, tuple(frontier), relation)
        pairs: list[tuple[str, str]] = []
        for source in frontier:
            for neighbor in found.get(source, ()):
                pairs.append((source, neighbor))
        visible = _visible(store, user_id, tuple(n for _, n in pairs), as_of)
        next_frontier: list[str] = []
        for source, neighbor in pairs:
            if neighbor not in visible:
                continue
            edges.append((source, relation, neighbor) if forward else (neighbor, relation, source))
            if neighbor in seen:
                continue
            seen.add(neighbor)
            next_frontier.append(neighbor)
        for node_id in next_frontier:
            if len(ordered) >= MAX_VIEW_NODES:
                break
            ordered.append(node_id)
        frontier = next_frontier
    return ordered, edges


def dag_view(
    store: CodingStore,
    user_id: str,
    node_id: str,
    hops: int = DEFAULT_HOPS,
    as_of: AsOf | None = None,
) -> DagView:
    """以 node_id 为中心返回 PMD 式双向 DAG 视图.

    Args:
        store: 编码记忆存储.
        user_id: scope 分区.
        node_id: 中心节点(切片 ID 或经验卡 ID).
        hops: 上溯/下行/取代链的最大跳数, 1..8.
        as_of: 时序坐标; 不可见节点不进视图(含中心节点本身).

    Raises:
        LineageNotFoundError: 节点 ID 为空或在该时序坐标下不可见.
        CodingMemoryValidationError: hops 超界.
    """
    if not node_id:
        raise LineageNotFoundError("dag_view requires a non-empty node id")
    if not 1 <= hops <= MAX_HOPS:
        raise CodingMemoryValidationError(f"hops must be in 1..{MAX_HOPS}, got {hops}")
    if node_id not in _visible(store, user_id, (node_id,), as_of):
        raise LineageNotFoundError("dag_view node is not visible", details={"node": node_id})
    parents, edges_up = _traverse(store, user_id, node_id, REL_DERIVED_FROM, True, hops, as_of)
    children, edges_down = _traverse(store, user_id, node_id, REL_DERIVED_FROM, False, hops, as_of)
    older, edges_old = _traverse(store, user_id, node_id, REL_SUPERSEDED_BY, False, hops, as_of)
    newer, edges_new = _traverse(store, user_id, node_id, REL_SUPERSEDED_BY, True, hops, as_of)
    siblings = _siblings(store, user_id, node_id, as_of)
    edges = tuple(dict.fromkeys([*edges_up, *edges_down, *edges_old, *edges_new]))
    return DagView(
        node=node_id,
        parents=tuple(parents),
        children=tuple(children),
        siblings=siblings,
        versions=tuple(reversed(older)) + tuple(newer),
        edges=edges,
    )


def _siblings(
    store: CodingStore, user_id: str, node_id: str, as_of: AsOf | None
) -> tuple[str, ...]:
    """与直接派生来源共派生的其它节点, 按发现序去重."""
    direct = store.lineage_targets(user_id, (node_id,), REL_DERIVED_FROM).get(node_id, ())
    if not direct:
        return ()
    found = store.lineage_sources(user_id, direct, REL_DERIVED_FROM)
    visible = _visible(store, user_id, tuple(n for group in found.values() for n in group), as_of)
    seen = {node_id}
    siblings: list[str] = []
    for group in found.values():
        for candidate in group:
            if candidate in seen or candidate not in visible:
                continue
            seen.add(candidate)
            siblings.append(candidate)
            if len(siblings) >= MAX_VIEW_NODES:
                return tuple(siblings)
    return tuple(siblings)


class DagApi:
    """CodingMemory 的 PMD 式 DAG 视图读取能力."""

    store: CodingStore

    def dag_view(
        self, user_id: str, node_id: str, hops: int = DEFAULT_HOPS, as_of: AsOf | None = None
    ) -> DagView:
        """以任一切片/经验卡为中心返回 parents/children/siblings/versions 视图."""
        with operation(self.store):
            return dag_view(self.store, user_id, node_id, hops=hops, as_of=as_of)
