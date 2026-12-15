"""依赖邻域的加载: 从种子节点向上取前提闭包, 读出自身判定与可见依赖组.

加载只读。调用方作用域内的节点读取自身判定; 别的作用域里只可能出现迁移账本登记
的来源切片, 按来源自己的作用域读取。邻域有上限: 超出后余下节点一律按「待补」处理
—— 宁可不交付, 也不在没看清依赖的情况下猜一个结论仍然成立。
"""

from __future__ import annotations

import sqlite3
from collections.abc import Mapping, Sequence

from dmsa.memory.kernel.support_eval import (
    CLAIM,
    LIMIT,
    SCOPE,
    FactRow,
    Graph,
    Intrinsic,
    SupportState,
    chunk_intrinsics,
    fact_intrinsics,
)
from dmsa.memory.kernel.support_groups import visible_groups
from dmsa.memory.kernel.support_lines import line_intrinsics
from dmsa.memory.kernel.support_nodes import (
    KIND_CHUNK,
    KIND_FACT,
    KIND_LINE,
    ClaimRules,
    Node,
    as_node,
    slots,
)
from dmsa.memory.kernel.support_progress_store import decisions_at
from dmsa.memory.kernel.support_revision import claim_rules
from dmsa.memory.kernel.support_store import Group

# 一次解析最多展开的依赖邻域节点数。
MAX_NODES = 2048
BATCH = 200


def fact_rows(
    db: sqlite3.Connection, scope: str, where: str, params: Sequence[object], rev: int
) -> dict[tuple[str, str], FactRow]:
    """按条件读取事实行, 并取该版本的状态.

    状态取不晚于该版本的最后一个事件; 事实已有事件账本但该版本之前还没有事件时,
    状态是初始的 active (不能用当前状态行回填, 否则后来的撤销会倒流进历史回看);
    只有从未记过事件的旧库事实才退回 ``fact_status`` 当前行。
    """
    ledger = (
        "(SELECT e.state FROM fact_status_events e WHERE e.user_id=f.user_id "
        "AND e.mid=f.mid AND e.body=f.body AND e.decided_revision<=? "
        "ORDER BY e.event_seq DESC LIMIT 1)"
    )
    any_event = (
        "EXISTS(SELECT 1 FROM fact_status_events x WHERE x.user_id=f.user_id "
        "AND x.mid=f.mid AND x.body=f.body)"
    )
    current = (
        "(SELECT s.state FROM fact_status s WHERE s.user_id=f.user_id "
        "AND s.mid=f.mid AND s.body=f.body)"
    )
    rows = db.execute(
        "SELECT f.mid,f.body,f.subject,f.relation,f.value,f.valid_from,f.valid_until,"
        f"f.revision,COALESCE({ledger},CASE WHEN {any_event} THEN 'active' "
        f"ELSE COALESCE({current},'active') END) AS state "
        f"FROM temporal_facts f WHERE f.user_id=? AND {where}",
        (rev, scope, *params),
    ).fetchall()
    found: dict[tuple[str, str], FactRow] = {}
    for row in rows:
        item = FactRow(
            mid=str(row["mid"]),
            body=str(row["body"]),
            subject=str(row["subject"]),
            relation=str(row["relation"]),
            value=str(row["value"]),
            valid_from=str(row["valid_from"] or ""),
            valid_until=str(row["valid_until"] or ""),
            revision=int(row["revision"]),
            state=str(row["state"]),
        )
        found[item.node] = item
    return found


def key_families(
    db: sqlite3.Connection, scope: str, keys: Sequence[tuple[str, str]], rev: int
) -> dict[tuple[str, str], list[FactRow]]:
    """读取这些 (主体, 关系) 键在该版本已知的全部断言, 供判定谁是现行."""
    families: dict[tuple[str, str], list[FactRow]] = {key: [] for key in keys}
    if not keys:
        return families
    values = ",".join("(?,?)" for _ in keys)
    flat = [part for key in keys for part in key]
    for row in fact_rows(
        db, scope, f"(f.subject,f.relation) IN (VALUES {values})", flat, rev
    ).values():
        families.setdefault((row.subject, row.relation), []).append(row)
    return families


def _deferred(graph: Graph, seen: dict[str, None], items: list[str]) -> None:
    """把超出邻域上限的节点记为待补, 不再展开它们的依赖."""
    for item in items:
        seen[item] = None
        graph.intrinsic[item] = Intrinsic(SupportState.PENDING, True, LIMIT)


def intrinsics_of(
    db: sqlite3.Connection,
    owner: str,
    nodes: Sequence[tuple[str, Node]],
    day: str,
    rev: int,
    rules: ClaimRules | None = None,
) -> dict[str, Intrinsic]:
    """计算给定节点各自的自身判定, 不沿依赖展开.

    读取路径逐批调用它; 增量同步只重算受影响的节点时也用它 —— 那些节点的上游前提
    判定没变, 不必跟着读出来。``owner`` 是调用方作用域, ``rules`` 为空时不读 01 的账本。
    """
    found: dict[str, Intrinsic] = {}
    parsed = dict(nodes)
    if not parsed:
        return found
    decided = decisions_at(db, list(parsed), rev)
    facts = [
        (item, node) for item, node in nodes if node.kind == KIND_FACT and node.scope == owner
    ]
    if facts:
        mids = sorted({node.key for _, node in facts})
        rows = fact_rows(db, owner, f"mid IN ({slots(mids)})", mids, rev)
        keys = sorted({(row.subject, row.relation) for row in rows.values()})
        found.update(
            fact_intrinsics(
                facts, rows, key_families(db, owner, keys, rev), day, rev, decided, rules
            )
        )
    chunks = [(item, node) for item, node in nodes if node.kind == KIND_CHUNK]
    if chunks:
        found.update(chunk_intrinsics(db, chunks, owner, rev, decided))
    lines = [
        (item, node) for item, node in nodes if node.kind == KIND_LINE and node.scope == owner
    ]
    if lines:
        found.update(line_intrinsics(db, lines, owner, day, rev, decided, rules))
    for item, node in nodes:
        if item not in found:
            found[item] = Intrinsic(
                SupportState.WITHDRAWN, False, CLAIM if node.scope == owner else SCOPE
            )
    return found


def load_graph(
    db: sqlite3.Connection,
    scope: str,
    seeds: Sequence[str],
    day: str,
    rev: int,
    *,
    guard: tuple[tuple[str, str], ...] | None = None,
    limit: int = MAX_NODES,
    known: Mapping[str, Sequence[Group]] | None = None,
) -> Graph:
    """从种子节点出发向上取依赖闭包 (前提方向), 逐批加载自身判定与可见依赖组.

    ``guard`` 是查询语境 (01 的条件维度): 给出时按 01 的可见断言判定事实行与原文行
    (空元组表示没有来自查询的条件), 为 None 时完全不读 01 的账本。

    ``known`` 是调用方按同一版本读好的可见依赖组 (结论 → 组): 给出时不再逐批回读
    依赖表, 整图同步用它避免把全部依赖组解析三遍; ``limit`` 是邻域上限, 整图同步
    应传 ``len(seeds)`` —— 超出上限的节点按待补处理, 那是读取路径的取舍, 不能
    带进可重建的索引里。
    """
    graph = Graph()
    rules = claim_rules(db, scope, day, rev, guard) if guard is not None else ClaimRules()
    queue = list(dict.fromkeys(seeds))
    seen: dict[str, None] = {}
    while queue:
        batch, queue = queue[:BATCH], queue[BATCH:]
        batch = [item for item in batch if item not in seen]
        if not batch:
            continue
        room = max(0, limit - len(seen))
        head, tail = batch[:room], batch[room:]
        if tail:
            _deferred(graph, seen, [*tail, *(item for item in queue if item not in seen)])
            queue = []
        if not head:
            continue
        for item in head:
            seen[item] = None
        graph.intrinsic.update(
            intrinsics_of(db, scope, [(item, as_node(item)) for item in head], day, rev, rules)
        )
        parsed = {item: as_node(item) for item in head}
        own = [item for item, node in parsed.items() if node.scope == scope]
        if known is None:
            graph.groups.update(visible_groups(db, scope, own, rev))
        else:
            for item in own:
                if item in known:
                    graph.groups[item] = list(known[item])
        for item in own:
            for group in graph.groups.get(item, ()):
                # 前提之外的来源根也要取自身判定: 根失效的组不能再支撑结论。
                queue.extend(
                    member
                    for member in (*group.premises, *group.extra_roots)
                    if member not in seen
                )
    return graph


__all__ = ["MAX_NODES", "fact_rows", "intrinsics_of", "key_families", "load_graph"]
