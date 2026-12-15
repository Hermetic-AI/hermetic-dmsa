"""增量失效传播: 只重算输入发生变化的节点的下游闭包.

变更检测来自账本而不是写入钩子 —— 事实看事件账本带来的自身判定变化, 依赖结构看
整图指纹, 显式引用看扫描水位 —— 所以任何写入路径 (包括别的进程和直接改库) 之后,
下一次同步都能追上; 重启后从已保存的进度继续, 没有进度就整体重建。

传播沿反向索引走: 种子是自身判定变了的节点, 受影响集合是它们的下游闭包 (前提 →
依赖它的结论)。集合内的结论先一律按「待补」重置, 再用工作列表重新推导: 状态或依据
集合发生变化的节点才继续向下唤醒。循环引用在重置后不能自证; 重复入队由队列去重
吸收; 下游闭包超过上限时退回整图, 保证结果与全量重算一致。

累加器只是「当前坐标」下可随时重建的缓存: 读取路径的重放不依赖它。
"""

from __future__ import annotations

import sqlite3
import time
from collections import deque
from dataclasses import dataclass
from datetime import date
from typing import Any

from dmsa.memory.kernel.support_citations import NOT_SCANNED, index_citations
from dmsa.memory.kernel.support_eval import Graph, Intrinsic, SupportState, derive
from dmsa.memory.kernel.support_load import load_graph
from dmsa.memory.kernel.support_nodes import require_scope
from dmsa.memory.kernel.support_progress_store import (
    CurrentState,
    Progress,
    current_states,
    read_progress,
    write_current,
    write_progress,
)
from dmsa.memory.kernel.support_rebuild import graph_nodes, rebuild_support
from dmsa.memory.kernel.support_store import (
    Group,
    all_groups,
    ensure_support_tables,
    graph_digest,
    scope_revision,
)
from dmsa.observability import observe_count

# 下游闭包超过这个规模就不再只算局部, 退回整图 (结果一致, 只是省不下计算)。
MAX_AFFECTED = 4096
# 自身判定允许被依赖组改写的两种状态 (撤销与争议不可改写)。
_OPEN = (SupportState.SUPPORTED, SupportState.PENDING)


@dataclass(frozen=True)
class SyncReport:
    """一次同步做了多少事; ``touched`` 是进入重算的节点数, 供成本对照使用."""

    scope: str
    revision: int
    day: str
    rebuilt: bool = False
    citations: int = 0
    seeds: int = 0
    touched: int = 0
    changed: int = 0
    graph_nodes: int = 0
    overflow: bool = False
    elapsed_ms: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        """返回可序列化的同步报告."""
        return dict(vars(self))


@dataclass(frozen=True)
class _Outcome:
    rebuilt: bool = False
    seeds: int = 0
    touched: int = 0
    changed: int = 0
    overflow: bool = False


def _signature(intrinsic: Intrinsic) -> str:
    """返回自身判定的指纹; 只有它变化时节点才成为传播的种子."""
    return f"{intrinsic.state.value}:{intrinsic.reason}"


def _closure(
    seeds: set[str], reverse: dict[str, list[str]], nodes: list[str]
) -> tuple[set[str], bool]:
    """沿反向索引取种子的下游闭包; 超过上限时返回整图并标记溢出."""
    affected = set(seeds)
    frontier = list(seeds)
    while frontier:
        found: list[str] = []
        for node in frontier:
            for conclusion in reverse.get(node, ()):
                if conclusion not in affected:
                    affected.add(conclusion)
                    found.append(conclusion)
                    if len(affected) > MAX_AFFECTED:
                        return set(nodes), True
        frontier = found
    return affected, False


def _evaluate(
    graph: Graph,
    nodes: list[str],
    closure: set[str],
    reverse: dict[str, list[str]],
    stored: dict[str, CurrentState],
) -> tuple[dict[str, SupportState], dict[str, tuple[str, ...]]]:
    """闭包内的结论重置为待补后用工作列表重新推导; 闭包外沿用已存结果."""
    states: dict[str, SupportState] = {}
    complete: dict[str, tuple[str, ...]] = {}
    for node in nodes:
        intrinsic = graph.intrinsic[node]
        record = stored.get(node)
        if node not in closure and record is not None:
            states[node] = SupportState(record.state)
            complete[node] = record.groups
        elif node in closure and graph.groups.get(node) and intrinsic.state in _OPEN:
            states[node] = SupportState.PENDING
        else:
            states[node] = intrinsic.state
    queue = deque(sorted(node for node in closure if graph.groups.get(node)))
    queued = set(queue)
    while queue:
        node = queue.popleft()
        queued.discard(node)
        state, done = derive(node, graph, states)
        if states[node] == state and complete.get(node, ()) == done:
            continue
        states[node], complete[node] = state, done
        for conclusion in reverse.get(node, ()):
            if conclusion in closure and conclusion not in queued:
                queue.append(conclusion)
                queued.add(conclusion)
    return states, complete


def _incremental(
    db: sqlite3.Connection,
    scope: str,
    groups: list[Group],
    rev: int,
    day: str,
    structural: bool,
) -> _Outcome:
    """种子检测 → 下游闭包 → 工作列表重算 → 只写发生变化的节点.

    ``groups`` 是调用方按同一版本读好的整图依赖组: 自身判定必须逐节点重算 (没有
    写入钩子, 变化只能从账本上看出来), 依赖组却不必再回读 —— 读取路径的邻域加载
    按批回读依赖表, 整图同步照做会把全部依赖组解析三遍。邻域上限也不适用: 超限
    节点按待补处理是读取路径的取舍, 带进索引就成了误停。
    """
    nodes = graph_nodes(groups)
    by_conclusion: dict[str, list[Group]] = {}
    reverse: dict[str, list[str]] = {}
    for group in groups:
        by_conclusion.setdefault(group.conclusion, []).append(group)
        # 前提之外的来源根失效同样要传到结论 (同源的转述不算独立支持)。
        for source in (*group.premises, *group.extra_roots):
            reverse.setdefault(source, []).append(group.conclusion)
    loaded = load_graph(
        db, scope, nodes, day, rev, limit=len(nodes), known=by_conclusion
    ).intrinsic
    graph = Graph(intrinsic={node: loaded[node] for node in nodes}, groups=by_conclusion)
    stored = current_states(db, scope, nodes)
    seeds = {
        node
        for node in nodes
        if node not in stored
        or stored[node].intrinsic != _signature(loaded[node])
        or (structural and graph.groups.get(node))
    }
    closure, overflow = _closure(seeds, reverse, nodes)
    states, complete = _evaluate(graph, nodes, closure, reverse, stored)
    updates: dict[str, CurrentState] = {}
    for node in sorted(closure):
        state, done = states[node].value, complete.get(node, ())
        signature = _signature(loaded[node])
        record = stored.get(node)
        if (
            record is None
            or (record.state, record.groups) != (state, done)
            or record.intrinsic != signature
        ):
            updates[node] = CurrentState(state, done, signature, rev)
    write_current(db, scope, rev, updates)
    return _Outcome(
        seeds=len(seeds),
        touched=len(closure),
        changed=len(updates),
        overflow=overflow,
    )


def sync_support(
    db: sqlite3.Connection,
    scope: str,
    *,
    revision: int | None = None,
    day: str | None = None,
    force: bool = False,
) -> SyncReport:
    """把累加器追到当前坐标 (或给定的版本与日期), 返回同步报告.

    没有进度、跨天 (有效期随日历变化) 或 ``force`` 时交给独立全量重算; 否则只处理
    自身判定变了的节点及其下游闭包。已是最新时不写库。状态与水位在同一事务内提交,
    中断后重跑得到同一结果; 与全量重算的比对见
    :mod:`dmsa.memory.kernel.support_verify`。
    """
    require_scope(scope)
    started = time.perf_counter()
    citations = index_citations(db, scope)
    ensure_support_tables(db)
    rev = scope_revision(db, scope) if revision is None else revision
    effective = day if day is not None else date.today().isoformat()
    groups = all_groups(db, scope, rev)
    nodes = graph_nodes(groups)
    fingerprint = graph_digest(groups)
    progress = read_progress(db, scope)

    def report(outcome: _Outcome) -> SyncReport:
        return SyncReport(
            scope,
            rev,
            effective,
            **vars(outcome),
            citations=citations,
            graph_nodes=len(nodes),
            elapsed_ms=round((time.perf_counter() - started) * 1000, 3),
        )

    fresh = (
        not force
        and progress is not None
        and progress.synced_day == effective
        and progress.synced_rev <= rev
    )
    upto_date = (
        fresh
        and progress is not None
        and progress.synced_rev == rev
        and progress.graph_hash == fingerprint
    )
    if upto_date:
        return report(_Outcome())
    outer = db.in_transaction
    if not outer:
        db.execute("BEGIN IMMEDIATE")
    try:
        if fresh and progress is not None:
            outcome = _incremental(
                db, scope, groups, rev, effective, progress.graph_hash != fingerprint
            )
        else:
            rebuild_support(db, scope, revision=rev, day=effective, persist=True)
            outcome = _Outcome(rebuilt=True, touched=len(nodes), changed=len(nodes))
        write_progress(
            db,
            scope,
            Progress(
                progress.scanned_rev if progress is not None else NOT_SCANNED,
                rev,
                effective,
                fingerprint,
            ),
        )
    except BaseException:
        if not outer:
            db.rollback()
        raise
    if not outer:
        db.commit()
    result = report(outcome)
    observe_count("dmsa.support.sync", 1)
    observe_count("dmsa.support.sync_touched", result.touched)
    observe_count("dmsa.support.sync_changed", result.changed)
    return result


__all__ = ["MAX_AFFECTED", "SyncReport", "sync_support"]
