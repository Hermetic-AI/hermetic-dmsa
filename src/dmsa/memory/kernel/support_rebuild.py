"""独立全量重算: 从事件账本与依赖登记重建一个 scope 的完整证据状态.

这是增量传播的对照答案, 所以刻意不共用它的算法:

- 事实状态在 Python 里按事件序号回放, 不用读取路径那条 SQL 子查询;
- 不动点用「前向链接」求 —— 先找出所有能被有效成员撑住的结论, 再让争议沿
  「成员全部有效或争议」的组向下传 —— 而不是把结论重置后逐个重算。

按组判定的规则 (组内全必需、组间任选、直接撤销与并列矛盾优先) 是规格本身, 三处
实现共用 :mod:`support_eval` 里的同一个纯函数。读路径的重放
(:mod:`support_state`) 与增量累加器 (:mod:`support_propagate`) 在测试里都与本模块
逐节点比对。
"""

from __future__ import annotations

import sqlite3
from collections.abc import Sequence
from dataclasses import replace
from datetime import date

from dmsa.memory.kernel.support_eval import (
    CLAIM,
    Graph,
    Intrinsic,
    SupportState,
    chunk_intrinsics,
    fact_intrinsics,
)
from dmsa.memory.kernel.support_lines import line_intrinsics
from dmsa.memory.kernel.support_load import fact_rows, key_families
from dmsa.memory.kernel.support_nodes import (
    KIND_CHUNK,
    KIND_CLAIM,
    KIND_FACT,
    KIND_LINE,
    Node,
    SupportError,
    as_node,
    slots,
)
from dmsa.memory.kernel.support_progress_store import (
    CurrentState,
    decisions_at,
    write_current,
)
from dmsa.memory.kernel.support_store import (
    Group,
    all_groups,
    ensure_support_tables,
    history_floor,
    scope_revision,
)

BATCH = 400


def _chunks(values: Sequence[str]) -> list[list[str]]:
    return [list(values[index : index + BATCH]) for index in range(0, len(values), BATCH)]


def replayed_states(
    db: sqlite3.Connection, scope: str, mids: Sequence[str], rev: int
) -> dict[tuple[str, str], str]:
    """按事件序号回放事实状态 (增量累加器与读取路径各自实现一遍, 互为对照).

    取不晚于该版本的最后一个事件; 事实有事件账本但该版本之前还没有事件时是初始的
    active; 从未记过事件的旧库事实才看 ``fact_status`` 当前行。
    """
    found: dict[tuple[str, str], str] = {}
    for batch in _chunks(mids):
        rows = db.execute(
            "SELECT mid,body,decided_revision,state FROM fact_status_events "
            f"WHERE user_id=? AND mid IN ({slots(batch)}) ORDER BY mid,body,event_seq",
            (scope, *batch),
        ).fetchall()
        for row in rows:
            key = (str(row["mid"]), str(row["body"]))
            found.setdefault(key, "active")
            if int(row["decided_revision"]) <= rev:
                found[key] = str(row["state"])
        for row in db.execute(
            f"SELECT mid,body,state FROM fact_status WHERE user_id=? AND mid IN ({slots(batch)})",
            (scope, *batch),
        ).fetchall():
            key = (str(row["mid"]), str(row["body"]))
            if key not in found:
                found[key] = str(row["state"])
    return found


def graph_nodes(groups: Sequence[Group]) -> list[str]:
    """返回图里的全部节点 (结论、前提与前提之外的来源根), 排序后便于结果稳定."""
    return sorted(
        {node for group in groups for node in (group.conclusion, *group.premises, *group.root)}
    )


def whole_graph(
    db: sqlite3.Connection, scope: str, day: str, rev: int
) -> tuple[Graph, list[Group]]:
    """一次性读出 scope 内正式登记的整张依赖图及每个节点的自身判定."""
    groups = all_groups(db, scope, rev)
    nodes = graph_nodes(groups)
    graph = Graph(groups={})
    for group in groups:
        graph.groups.setdefault(group.conclusion, []).append(group)
    by_kind: dict[str, list[tuple[str, Node]]] = {}
    for node in nodes:
        by_kind.setdefault(as_node(node).kind, []).append((node, as_node(node)))
    decisions = decisions_at(db, nodes, rev) if nodes else {}
    facts = by_kind.get(KIND_FACT, [])
    for batch in _chunks([item for item, _ in facts]):
        parsed = [(item, as_node(item)) for item in batch]
        mids = sorted({node.key for _, node in parsed})
        rows = fact_rows(db, scope, f"mid IN ({slots(mids)})", mids, rev)
        replayed = replayed_states(db, scope, mids, rev)
        for key, state in replayed.items():
            if key in rows:
                rows[key] = replace(rows[key], state=state)
        keys = sorted({(row.subject, row.relation) for row in rows.values()})
        graph.intrinsic.update(
            fact_intrinsics(parsed, rows, key_families(db, scope, keys, rev), day, rev, decisions)
        )
    chunks = [(item, node) for item, node in by_kind.get(KIND_CHUNK, []) if node.scope == scope]
    foreign = [(item, node) for item, node in by_kind.get(KIND_CHUNK, []) if node.scope != scope]
    if chunks or foreign:
        graph.intrinsic.update(chunk_intrinsics(db, [*chunks, *foreign], scope, rev, decisions))
    lines = [(item, node) for item, node in by_kind.get(KIND_LINE, []) if node.scope == scope]
    if lines:
        graph.intrinsic.update(line_intrinsics(db, lines, scope, day, rev, decisions))
    for item, _node in by_kind.get(KIND_CLAIM, []):
        graph.intrinsic[item] = Intrinsic(SupportState.WITHDRAWN, False, CLAIM)
    return graph, groups


def forward_chain(graph: Graph) -> dict[str, tuple[SupportState, tuple[str, ...]]]:
    """用前向链接求最小不动点: 先撑起有效集, 再传争议, 其余待补.

    自身已撤销或争议的节点 (以及没有依赖组的叶子) 直接取自身判定, 不参与推导。
    组声明了前提之外的来源根时, 根还没有进入有效集的组不参与 (同源的转述不算独立支持)。
    """
    supported, disputed = set(), set()
    result: dict[str, tuple[SupportState, tuple[str, ...]]] = {}
    open_nodes: list[str] = []
    for node, intrinsic in graph.intrinsic.items():
        if graph.groups.get(node) and intrinsic.state in (
            SupportState.SUPPORTED,
            SupportState.PENDING,
        ):
            open_nodes.append(node)
        else:
            result[node] = (intrinsic.state, ())
            if intrinsic.state == SupportState.SUPPORTED:
                supported.add(node)
            elif intrinsic.state == SupportState.DISPUTED:
                disputed.add(node)
    pending = open_nodes
    growing = True
    while pending and growing:
        growing, remaining = False, []
        for node in pending:
            grounded = [
                group
                for group in graph.groups[node]
                if all(root in supported for root in group.extra_roots)
            ]
            done = tuple(
                group.group_id
                for group in grounded
                if all(member in supported for member in group.premises)
            )
            if done:
                result[node] = (SupportState.SUPPORTED, done)
                supported.add(node)
                growing = True
            else:
                remaining.append(node)
        pending = remaining
    spreading = True
    while pending and spreading:
        spreading = False
        for node in list(pending):
            if any(
                all(member in supported or member in disputed for member in group.premises)
                and all(root in supported for root in group.extra_roots)
                for group in graph.groups[node]
            ):
                disputed.add(node)
                result[node] = (SupportState.DISPUTED, ())
                pending.remove(node)
                spreading = True
    for node in pending:
        result[node] = (SupportState.PENDING, ())
    # 较晚成立的第二组依据也要保留，不能在第一次得到支持时冻结依据列表。
    for node in open_nodes:
        if node in supported:
            result[node] = (
                SupportState.SUPPORTED,
                tuple(
                    group.group_id
                    for group in graph.groups[node]
                    if all(item in supported for item in (*group.premises, *group.extra_roots))
                ),
            )
    return result


def _track_versions(db: sqlite3.Connection) -> None:
    """全量重建时安装版本凭据，增量只给真正重写的节点记版本。"""
    db.execute(
        "CREATE TABLE IF NOT EXISTS support_stamps("
        "user_id TEXT,node TEXT,revision INTEGER,PRIMARY KEY(user_id,node)) WITHOUT ROWID"
    )
    for name, event in (("insert", "INSERT"), ("update", "UPDATE OF state,groups,intrinsic")):
        db.execute(
            f"CREATE TRIGGER IF NOT EXISTS support_stamp_{name} AFTER {event} ON support_current "
            "BEGIN INSERT INTO support_stamps VALUES(NEW.user_id,NEW.node,NEW.computed_rev) "
            "ON CONFLICT(user_id,node) DO UPDATE SET revision=excluded.revision; END"
        )
    db.execute(
        "CREATE TRIGGER IF NOT EXISTS support_stamp_delete AFTER DELETE ON support_current "
        "BEGIN DELETE FROM support_stamps WHERE user_id=OLD.user_id AND node=OLD.node; END"
    )


def rebuild_support(
    db: sqlite3.Connection,
    scope: str,
    *,
    revision: int | None = None,
    day: str | None = None,
    persist: bool = False,
) -> dict[str, tuple[SupportState, tuple[str, ...]]]:
    """独立全量重算 scope 内正式登记的整张依赖图; ``persist`` 时整体覆盖累加器."""
    if persist:
        ensure_support_tables(db)
        _track_versions(db)
    rev = scope_revision(db, scope) if revision is None else revision
    if revision is not None and rev < history_floor(db, scope):
        raise SupportError("history_unknown")
    effective = day if day is not None else date.today().isoformat()
    graph, _groups = whole_graph(db, scope, effective, rev)
    result = forward_chain(graph)
    if persist:
        write_current(
            db,
            scope,
            rev,
            {
                node: CurrentState(
                    state.value,
                    complete,
                    f"{graph.intrinsic[node].state.value}:{graph.intrinsic[node].reason}",
                    rev,
                )
                for node, (state, complete) in result.items()
            },
            replace=True,
        )
    return result


__all__ = ["forward_chain", "graph_nodes", "rebuild_support", "whole_graph"]
