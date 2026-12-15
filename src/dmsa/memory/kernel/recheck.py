"""库内证据复查的规则版: 触发判断、一次性查询计划与只读取证.

本模块只做纯计算: 输入首轮候选、可用修订索引与预算, 输出「停止」或「一次有界
补查计划」; 数据库读取由调用方注入的只读端口完成, 便于测试计数、超时注入与
离线重放. 不修改检索主入口, 不合成新事实, 不递归调用公开 Search, 也不执行记忆
文本里的任何指令.

设计约束(算法说明见 ``docs/algorithms/1214-recheck.md``):

- 只对候选自身可观察的信号触发: 同范围数值冲突、已知修订指针、条款引用缺失、
  已有失效标志。不做全库预扫描来猜测「是否还有别的版本」。
- 每次检索最多一次批量读取; 额度在执行前扣减, 超时或异常同样计为已使用。
- 补查读取必须继续受 scope、known_rev、valid_at 与候选上限约束, 由适配器在
  SQL 层完成, 不做「先跨用户取回再过滤」。
- 首轮候选已能被写入版本排出先后时, 视为排序/状态问题, 直接停止并留待 03/05
  处理, 不把已有候选算作补查救回。

结构: 数据结构在 :mod:`dmsa.memory.kernel.recheck_types`, 文本解析在
:mod:`dmsa.memory.kernel.recheck_text`, 触发规则在
:mod:`dmsa.memory.kernel.recheck_signals`, 合并与收益记账在
:mod:`dmsa.memory.kernel.recheck_merge`; 本模块是规则层公开入口。
"""

from __future__ import annotations

import time
from collections.abc import Sequence

from dmsa.memory.coding.models import CodingMemoryValidationError
from dmsa.memory.kernel.recheck_signals import (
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
    if known_rev is not None and (isinstance(known_rev, bool) or known_rev < 0):
        raise CodingMemoryValidationError("known_rev must be a nonnegative integer")
    if already_rechecked:
        return _stop_decision(query, STOP_ALREADY, selected, known_rev=known_rev, valid_at=valid_at)
    if selected.max_lookups < 1:
        return _stop_decision(query, STOP_BUDGET, selected, known_rev=known_rev, valid_at=valid_at)
    if not candidates:
        return _stop_decision(
            query, STOP_NO_EVIDENCE, selected, known_rev=known_rev, valid_at=valid_at
        )
    resolved = [pair for pair in conflict_pairs(candidates) if ordered_by_revision(pair)]
    inverted = any(ordering_inverted(pair, candidates) for pair in resolved)
    signals: list[str] = []
    targets: list[RecheckTarget] = []
    collect_targets(candidates, keys, signals, targets)
    if not signals:
        reason = STOP_ORDERED if inverted else STOP_HEALTHY
        return _stop_decision(query, reason, selected, known_rev=known_rev, valid_at=valid_at)
    unique: list[RecheckTarget] = []
    seen: set[tuple[str, str]] = set()
    for target in targets:
        marker = (target.kind, target.key)
        if marker in seen:
            continue
        seen.add(marker)
        unique.append(target)
        if len(unique) >= MAX_TARGETS:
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
    remaining = budget or decision.budget
    if not decision.should_lookup:
        return LookupOutcome(attempted=False, rows=(), reason=decision.reason, budget=remaining)
    if remaining.max_lookups < 1:
        return LookupOutcome(
            attempted=False,
            rows=(),
            targets=decision.targets,
            reason=STOP_BUDGET,
            budget=remaining,
        )
    spent = remaining.consume()
    started = time.perf_counter()
    rows: tuple[RecheckRow, ...] = ()
    error = ""
    try:
        with timed("dmsa.recheck.lookup.latency"):
            fetched = lookup(
                decision.targets,
                limit=decision.limit or remaining.max_candidates,
                known_rev=decision.known_rev,
                valid_at=decision.valid_at,
            )
        unique: dict[tuple[str, int], RecheckRow] = {}
        for row in fetched:
            unique.setdefault((row.source_id, row.revision), row)
        rows = tuple(unique.values())
    except Exception as exc:  # 补查是增量能力, 失败只降级不打断检索
        error = type(exc).__name__
    elapsed_ms = (time.perf_counter() - started) * 1000.0
    get_registry().counter(_LOOKUPS, help="实际执行补查读取的次数").inc()
    get_registry().counter(_ROWS, help="补查读到的来源条数").inc(len(rows))
    observe_count("dmsa.recheck.rows", len(rows))
    return LookupOutcome(
        attempted=True,
        rows=rows,
        targets=decision.targets,
        elapsed_ms=elapsed_ms,
        error=error,
        reason="failed" if error else "executed",
        budget=spent,
    )
