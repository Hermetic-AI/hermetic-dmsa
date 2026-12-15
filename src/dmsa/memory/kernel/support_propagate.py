"""增量失效传播: 账本驱动的种子 → 下游闭包 → 只重算这一部分节点.

变更检测不靠写入钩子, 也不重算整图的自身判定: 自上次同步以来新增的账行 (显式决定、
事实与事实事件、状态行、属性陈述)、统计有更新的切片、结构变更日志里的依赖组, 各自指明
哪些节点的自身判定可能变了 (:mod:`support_seeds`)。任何写入路径 —— 别的进程、直接改库
—— 之后, 下一次同步都能追上; 重启后从已保存的水位继续, 没有水位、跨天 (有效期随日历
变化)、给了显式版本或账本不足以判断时整体重建。

传播沿反查表走: 种子是自身判定变了 (或依赖组变了) 的节点, 受影响集合是它们的下游闭包
(前提 / 来源根 → 依赖它的结论), 每一步都走索引。集合内的结论重新推导到不动点
(:mod:`support_settle`, 集合外的前提沿用已存结果); 下游闭包超过上限时退回整图, 保证结果
与全量重算一致。同步的成本因此只与变更量及其下游有关, 与图的大小无关。

累加器只是「当前坐标」下可随时重建的缓存: 读取路径的重放不依赖它。
"""

from __future__ import annotations

import sqlite3
import time
from dataclasses import dataclass, replace
from datetime import date
from typing import Any

from dmsa.memory.coding.trust_store import now_seconds
from dmsa.memory.kernel.support_citations import NOT_SCANNED, index_citations
from dmsa.memory.kernel.support_eval import Graph, Intrinsic
from dmsa.memory.kernel.support_load import intrinsics_of
from dmsa.memory.kernel.support_nodes import as_node, require_scope, slots
from dmsa.memory.kernel.support_progress_store import (
    CurrentState,
    Progress,
    clear_edits,
    current_states,
    read_progress,
    write_current,
    write_progress,
)
from dmsa.memory.kernel.support_rebuild import rebuild_support
from dmsa.memory.kernel.support_reverse import dependents, link_roots
from dmsa.memory.kernel.support_seeds import Plan, plan_changes
from dmsa.memory.kernel.support_settle import edges, settle
from dmsa.memory.kernel.support_store import ensure_support_tables, groups_of, scope_revision
from dmsa.observability import observe_count

# 下游闭包超过这个规模就不再只算局部, 退回整图 (结果一致, 只是省不下计算)。
MAX_AFFECTED = 4096
# 图超过 WHOLE_ABOVE 个节点、且受影响的超过其 WHOLE_SHARE 分之一时, 也直接整体重算。
WHOLE_ABOVE = 64
WHOLE_SHARE = 5
BATCH = 500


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
    fresh: int = 0
    gone: int = 0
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
    fresh: int = 0
    gone: int = 0
    overflow: bool = False


@dataclass(frozen=True)
class _Caught:
    """一次成功的增量同步: 新的水位与工作量."""

    progress: Progress
    outcome: _Outcome


def _signature(intrinsic: Intrinsic) -> str:
    """返回自身判定的指纹; 只有它变化时节点才需要重写索引行."""
    return f"{intrinsic.state.value}:{intrinsic.reason}"


def _closure(db: sqlite3.Connection, scope: str, starts: set[str], rev: int) -> set[str] | None:
    """沿反查表取种子的下游闭包; 超过上限时返回 None (调用方退回整图)."""
    affected = set(starts)
    frontier = sorted(starts)
    while frontier:
        found: set[str] = set()
        for index in range(0, len(frontier), BATCH):
            found |= dependents(db, scope, frontier[index : index + BATCH], rev)
        found -= affected
        affected |= found
        if len(affected) > MAX_AFFECTED:
            return None
        frontier = sorted(found)
    return affected


def _trusted_seeds(
    db: sqlite3.Connection, scope: str, plan: Plan, day: str, rev: int
) -> set[str]:
    """信任状态真的变了的那几个节点 (切片统计有更新的切片与它所在消息的原文行).

    统计每次检索都会更新 (``retrieved`` 加一), 水位只圈得出候选; 候选的自身判定没变
    就不进受影响集合 —— 没有变更的同步不该报告任何工作量。
    """
    candidates = sorted(plan.trusted)
    if not candidates:
        return set()
    parsed = [(node, as_node(node)) for node in candidates]
    fresh = intrinsics_of(db, scope, parsed, day, rev)
    stored = current_states(db, scope, candidates)
    return {
        node
        for node in candidates
        if node not in stored or stored[node].intrinsic != _signature(fresh[node])
    }


def _catch_up(
    db: sqlite3.Connection, scope: str, progress: Progress, rev: int, day: str, now: int
) -> tuple[_Caught | None, bool]:
    """按账本追到当前坐标.

    返回 (结果, 是否溢出): 账本不够时结果为空, 调用方整体重算 (此时不做任何写入)。
    """
    plan = plan_changes(db, scope, progress.synced_rev, rev, progress.trust_at)
    if plan.rebuild:
        return None, False
    if plan.edited:
        link_roots(db, scope, plan.edited)
    starts = plan.seeds | plan.fresh | plan.conclusions
    starts |= _trusted_seeds(db, scope, plan, day, rev)
    starts -= plan.gone
    affected = _closure(db, scope, starts, rev)
    if affected is None:
        return None, True
    if len(affected) > WHOLE_ABOVE and len(affected) * WHOLE_SHARE > progress.node_count:
        # 波及大半个图时整体重算反而便宜: 它按批读整图, 每个节点的成本只有逐点反查的
        # 几分之一。小图不设这条 —— 两种做法都只有几毫秒, 让增量路径保持可预期。
        return None, False
    parsed = [(node, as_node(node)) for node in sorted(affected)]
    graph = Graph(intrinsic=intrinsics_of(db, scope, parsed, day, rev), groups={})
    for index in range(0, len(parsed), BATCH):
        window = [node for node, _ in parsed[index : index + BATCH]]
        graph.groups.update(groups_of(db, scope, window, rev))
    reverse, outside = edges(graph, affected)
    stored = current_states(db, scope, sorted(outside | affected))
    if any(node not in stored for node in outside):
        return None, False  # 集合外的前提没有索引行: 索引不完整, 整体重算一次就追平了。
    if plan.gone:
        gone = sorted(plan.gone)
        for index in range(0, len(gone), BATCH):
            window = gone[index : index + BATCH]
            db.execute(
                f"DELETE FROM support_current WHERE user_id=? AND node IN ({slots(window)})",
                (scope, *window),
            )
    states, complete = settle(graph, affected, stored, outside, reverse)
    updates: dict[str, CurrentState] = {}
    for node, _ in parsed:
        state, done = states[node].value, complete.get(node, ())
        signature = _signature(graph.intrinsic[node])
        record = stored.get(node)
        if record is None or (record.state, record.groups, record.intrinsic) != (
            state,
            done,
            signature,
        ):
            updates[node] = CurrentState(state, done, signature, rev)
    write_current(db, scope, rev, updates)
    return (
        _Caught(
            replace(
                progress,
                synced_rev=rev,
                trust_at=now,
                node_count=progress.node_count + len(plan.fresh) - len(plan.gone),
            ),
            _Outcome(
                seeds=len(starts),
                touched=len(affected),
                changed=len(updates) + len(plan.gone),
                fresh=len(plan.fresh),
                gone=len(plan.gone),
            ),
        ),
        False,
    )


def _rebuild(
    db: sqlite3.Connection, scope: str, scanned: int, rev: int, day: str, now: int, overflow: bool
) -> _Caught:
    """独立全量重算并整体覆盖累加器 (与增量互为对照的那一套实现)."""
    result = rebuild_support(db, scope, revision=rev, day=day, persist=True)
    link_roots(db, scope)
    outcome = _Outcome(rebuilt=True, touched=len(result), changed=len(result), overflow=overflow)
    return _Caught(Progress(scanned, rev, day, "", now, len(result)), outcome)


def sync_support(
    db: sqlite3.Connection,
    scope: str,
    *,
    revision: int | None = None,
    day: str | None = None,
    force: bool = False,
) -> SyncReport:
    """把累加器追到当前坐标 (或给定的版本与日期), 返回同步报告.

    默认 (当前坐标) 走账本驱动的增量同步; 没有水位、跨天、``force`` 或给了显式版本时
    交给独立全量重算。已是最新时不写节点。水位推进与结构变更日志的消费在同一事务内
    提交, 中断后重跑得到同一结果; 与全量重算的比对见 :mod:`support_verify`。
    """
    require_scope(scope)
    started = time.perf_counter()
    citations = index_citations(db, scope)
    ensure_support_tables(db)
    rev = scope_revision(db, scope) if revision is None else revision
    effective = day if day is not None else date.today().isoformat()
    outer = db.in_transaction
    if not outer:
        db.execute("BEGIN IMMEDIATE")
    try:
        progress = read_progress(db, scope)
        now = now_seconds()
        caught: _Caught | None = None
        overflow = False
        if (
            not force
            and revision is None
            and progress is not None
            and progress.synced_day == effective
            and progress.synced_rev <= rev
        ):
            caught, overflow = _catch_up(db, scope, progress, rev, effective, now)
        scanned = progress.scanned_rev if progress is not None else NOT_SCANNED
        final = caught or _rebuild(db, scope, scanned, rev, effective, now, overflow)
        write_progress(db, scope, final.progress)
        clear_edits(db, scope)
    except BaseException:
        if not outer:
            db.rollback()
        raise
    if not outer:
        db.commit()
    result = SyncReport(
        scope,
        rev,
        effective,
        **vars(final.outcome),
        citations=citations,
        graph_nodes=final.progress.node_count,
        elapsed_ms=round((time.perf_counter() - started) * 1000, 3),
    )
    observe_count("dmsa.support.sync", 1)
    observe_count("dmsa.support.sync_touched", result.touched)
    observe_count("dmsa.support.sync_changed", result.changed)
    return result


__all__ = ["MAX_AFFECTED", "WHOLE_ABOVE", "WHOLE_SHARE", "SyncReport", "sync_support"]
