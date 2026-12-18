"""纯规则规划与一次共享额度的只读补查。"""

from __future__ import annotations

import time
from collections.abc import Sequence
from dataclasses import replace
from itertools import islice

from dmsa.memory.coding.models import CodingMemoryValidationError
from dmsa.memory.kernel.recheck_signals import (
    MAX_SIGNALS,
    collect_targets,
    conflict_pairs,
    ordered_by_revision,
    ordering_inverted,
)
from dmsa.memory.kernel.recheck_text import MAX_LOOKUP_TERMS, same_clause
from dmsa.memory.kernel.recheck_types import (
    MAX_TARGETS,
    SIGNAL_CONFLICT,
    SIGNAL_DISPUTED,
    SIGNAL_OBSOLETE,
    SIGNAL_REFERENCE,
    SIGNAL_REVISION,
    SIGNAL_UNSUPPORTED,
    STOP_ALREADY,
    STOP_BUDGET,
    STOP_HEALTHY,
    STOP_NO_EVIDENCE,
    STOP_NO_KEY,
    STOP_ORDERED,
    Action,
    LookupOutcome,
    ReadMeter,
    RecheckBudget,
    RecheckCandidate,
    RecheckDecision,
    RecheckKey,
    RecheckLookup,
    RecheckRow,
    RecheckTarget,
    TargetKind,
)
from dmsa.observability import observe_count, timed
from dmsa.observability.metrics import get_registry

__all__ = [
    "MAX_LOOKUP_TERMS",
    "MAX_TARGETS",
    "SIGNAL_CONFLICT",
    "SIGNAL_DISPUTED",
    "SIGNAL_OBSOLETE",
    "SIGNAL_REFERENCE",
    "SIGNAL_REVISION",
    "SIGNAL_UNSUPPORTED",
    "STOP_ALREADY",
    "STOP_BUDGET",
    "STOP_HEALTHY",
    "STOP_NO_EVIDENCE",
    "STOP_NO_KEY",
    "STOP_ORDERED",
    "Action",
    "LookupOutcome",
    "RecheckBudget",
    "RecheckCandidate",
    "RecheckDecision",
    "RecheckKey",
    "RecheckLookup",
    "RecheckRow",
    "RecheckTarget",
    "TargetKind",
    "lookup_once",
    "plan_recheck",
    "same_clause",
]

_TRIGGERED = "dmsa_recheck_planned_total"
_STOPPED = "dmsa_recheck_stopped_total"
_LOOKUPS = "dmsa_recheck_lookups_total"
_ROWS = "dmsa_recheck_rows_total"


def _stop_decision(
    query: str,
    reason: str,
    budget: RecheckBudget,
    *,
    known_rev: int | None,
    valid_at: str | None,
    signals: tuple[str, ...] = (),
) -> RecheckDecision:
    """构造停止决策并记账; 停止不消耗补查额度."""
    get_registry().counter(_STOPPED, help="复查规则判定停止的次数").inc()
    return RecheckDecision(
        action="stop",
        reason=reason,
        query=query,
        signals=signals,
        budget=budget,
        known_rev=known_rev,
        valid_at=valid_at,
    )


def plan_recheck(
    query: str,
    candidates: Sequence[RecheckCandidate],
    *,
    budget: RecheckBudget | None = None,
    known_rev: int | None = None,
    valid_at: str | None = None,
    keys: Sequence[RecheckKey] = (),
    already_rechecked: bool = False,
) -> RecheckDecision:
    """决定是否值得补查一次, 并给出目标、收窄词、版本与有效日上限.

    ``keys`` 是调用方提供的可用修订/引用索引(白名单); 候选正文自带的编号从
    首轮可见证据推导, 同样只在本 scope 内使用. 返回停止时绝不消耗额度.
    """
    if not isinstance(query, str) or not query.strip():
        raise CodingMemoryValidationError("query must be nonempty text")
    selected = budget or RecheckBudget()
    if known_rev is not None and (type(known_rev) is not int or known_rev < 0):
        raise CodingMemoryValidationError("known_rev must be a nonnegative integer")
    if already_rechecked:
        return _stop_decision(query, STOP_ALREADY, selected, known_rev=known_rev, valid_at=valid_at)
    if not selected.available or (
        selected.deadline is not None and time.monotonic() >= selected.deadline
    ):
        return _stop_decision(query, STOP_BUDGET, selected, known_rev=known_rev, valid_at=valid_at)
    if not candidates:
        return _stop_decision(
            query, STOP_NO_EVIDENCE, selected, known_rev=known_rev, valid_at=valid_at
        )
    resolved = [
        pair for pair in conflict_pairs(candidates[:MAX_SIGNALS]) if ordered_by_revision(pair)
    ]
    inverted = any(ordering_inverted(pair, candidates) for pair in resolved)
    signals: list[str] = []
    targets: list[RecheckTarget] = []
    collect_targets(candidates, keys, signals, targets, query=query)
    if not signals:
        reason = STOP_ORDERED if inverted else STOP_HEALTHY
        return _stop_decision(query, reason, selected, known_rev=known_rev, valid_at=valid_at)
    unique: list[RecheckTarget] = []
    seen: set[tuple[str, str]] = set()
    for target in targets:
        if (
            target.max_revision is not None
            and known_rev is not None
            and target.max_revision > known_rev
        ):
            continue
        marker = (target.kind, target.key.casefold())
        if marker in seen:
            continue
        seen.add(marker)
        unique.append(target)
        if len(unique) >= selected.max_targets:
            break
    if not unique:
        return _stop_decision(
            query,
            STOP_NO_KEY,
            selected,
            known_rev=known_rev,
            valid_at=valid_at,
            signals=tuple(dict.fromkeys(signals)),
        )
    get_registry().counter(_TRIGGERED, help="复查规则产出补查计划的次数").inc()
    return RecheckDecision(
        action="lookup",
        reason="unresolved_signal",
        query=query,
        signals=tuple(dict.fromkeys(signals)),
        targets=tuple(unique),
        limit=selected.max_candidates,
        known_rev=known_rev,
        valid_at=valid_at,
        budget=selected,
    )


def lookup_once(
    lookup: RecheckLookup,
    decision: RecheckDecision,
    *,
    budget: RecheckBudget | None = None,
) -> LookupOutcome:
    """执行一次有界只读补查; 先扣额度再取证, 异常与超时同样视为已使用.

    返回新增来源与消耗诊断(条数、耗时、错误类型、剩余额度)。若决策是停止或
    额度已用尽, 不调用端口且 ``attempted`` 为 False。
    """
    initial = decision.budget
    remaining = budget or initial
    if not decision.should_lookup:
        if decision.reason == STOP_BUDGET:
            remaining = remaining.consume()
        return LookupOutcome(False, (), reason=decision.reason, budget=remaining)
    start_clock = time.perf_counter()
    started = time.monotonic()
    deadline = min(
        t for t in (initial.deadline, remaining.deadline, started + 0.1) if t is not None
    )
    if started >= deadline or not remaining.claim(initial):
        return LookupOutcome(False, (), reason=STOP_BUDGET, budget=remaining.consume())
    cap = min(initial.max_candidates, remaining.max_candidates, decision.limit or 50)
    targets = tuple(dict.fromkeys(decision.targets))[
        : min(initial.max_targets, remaining.max_targets)
    ]
    spent = remaining.consume()
    # Windows 的 monotonic 可能只有约 16ms 精度，时长与 SQLite 执行预算用高精度时钟。
    meter = ReadMeter(start_clock + (deadline - started))
    rows: tuple[RecheckRow, ...] = ()
    error = ""
    try:
        with timed("dmsa.recheck.lookup.latency"):
            batch = (
                getattr(lookup, "read_batch", None) if hasattr(type(lookup), "read_batch") else None
            )
            port = batch if batch is not None else lookup
            fetched = port(
                targets,
                limit=cap,
                known_rev=decision.known_rev,
                valid_at=decision.valid_at,
                **({"meter": meter} if batch else {}),
            )
            unique: dict[tuple[str, int], RecheckRow] = {}
            for row in islice(fetched, cap):
                if batch is None:
                    meter.returned += 1
                if time.perf_counter() >= meter.deadline or time.monotonic() >= deadline:
                    break
                if decision.known_rev is not None and row.revision > decision.known_rev:
                    continue
                if decision.valid_at and (
                    row.valid_from > decision.valid_at
                    or (row.valid_until and row.valid_until <= decision.valid_at)
                ):
                    continue
                unique.setdefault((row.source_id, row.revision), row)
            rows = tuple(unique.values())
    except Exception as exc:  # 增量读取失败不影响已通过的首轮
        error = type(exc).__name__
    finished = time.perf_counter()
    if finished >= meter.deadline or time.monotonic() >= deadline or error == "RecheckTimeout":
        rows, error = (), "TimeoutError"
    spent = replace(
        spent,
        max_candidates=min(initial.max_candidates, remaining.max_candidates) - meter.returned,
        max_targets=min(initial.max_targets, remaining.max_targets) - len(targets),
        max_sql=remaining.max_sql - meter.sql,
    )
    get_registry().counter(_LOOKUPS, help="实际执行补查读取的次数").inc()
    get_registry().counter(_ROWS, help="补查实际返回行数").inc(meter.returned)
    observe_count("dmsa.recheck.rows", meter.returned)
    observe_count("dmsa.recheck.sql", meter.sql)
    return LookupOutcome(
        attempted=True,
        rows=rows,
        targets=targets,
        elapsed_ms=(finished - start_clock) * 1000,
        error=error,
        reason="failed" if error else "executed",
        budget=spent,
        sql_count=meter.sql,
        returned_rows=meter.returned,
    )


def finish_read(outcome: LookupOutcome, *, epoch_changed: bool = False) -> LookupOutcome:
    """统一截止时间也覆盖补回来源的可见性复核；失败保留真实开销。"""
    deadline = outcome.budget.deadline
    if epoch_changed:
        return replace(outcome, rows=(), reason="epoch_changed", error="EpochChanged")
    if (
        outcome.attempted
        and deadline is not None
        and time.monotonic() >= deadline
        and not outcome.error
    ):
        return replace(outcome, rows=(), reason="failed", error="TimeoutError")
    return outcome
