"""证据状态的统一查询入口: 事实视图、通用检索、历史回看与其他方向共用这一个判定.

``resolve_support(查询上下文, 断言或片段)`` 返回有效 / 待补 / 争议 / 撤销之一及可见
依据。先应用作用域 —— 调用方只能问自己作用域内的节点, 也只能看到自己作用域内的
依据 —— 再按事实有效日 ``valid_at`` 与已知版本上限 ``known_rev`` 解析。

判定不依赖任何缓存: 每次都从事件账本与依赖登记重放, 所以多条读取路径、多个进程、
重启前后对同一事实得到同一个结论。原文里的显式因果引用按 scope 惰性物化 (幂等、
可重放); 只读连接物化失败时退回「只用已物化的依赖」, 不影响读取。
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any

from dmsa.memory.adapters.text import valid_date
from dmsa.memory.kernel.support_citations import index_citations
from dmsa.memory.kernel.support_eval import (
    MAX_REV,
    SCOPE,
    Intrinsic,
    SupportState,
    solve,
)
from dmsa.memory.kernel.support_load import load_graph
from dmsa.memory.kernel.support_nodes import SupportError, as_node, node_scope, require_scope
from dmsa.memory.kernel.support_revision import query_context
from dmsa.memory.kernel.support_store import Group, history_floor
from dmsa.observability import get_logger, observe_count

_logger = get_logger("dmsa.memory.kernel.support_state")

# 可作现状交付的两种状态; 争议必须带说明一起交付。
CURRENT = (SupportState.SUPPORTED, SupportState.DISPUTED)
# 连接只读或被别的写入方锁住时物化显式引用会失败; 这些关键字之外的故障照常上抛。
_SOFT_FAILURES = ("readonly", "locked", "busy")
_DERIVED_REASON = {
    SupportState.SUPPORTED: "supported",
    SupportState.DISPUTED: "contested",
    SupportState.PENDING: "support_lost",
}


@dataclass(frozen=True)
class SupportContext:
    """查询上下文: 作用域、事实有效日、已知版本上限, 以及是否按 01 的可见断言判定.

    ``valid_at`` 为空表示问「现在」(取当天); ``known_rev`` 为空表示不限制已知版本
    (只看当时的证据时要显式给出)。``claims`` 为真时读取方向 01 的可见断言: 被取代、
    被撤回、落入例外窗口的断言不作现状, 带条件的断言不被同键的另一取值取代;
    ``query`` 给出查询原文时再按它的条件语境 (如「工作日」) 判定适用范围。
    """

    scope: str
    valid_at: str | None = None
    known_rev: int | None = None
    claims: bool = False
    query: str = ""

    def __post_init__(self) -> None:
        """校验作用域与版本上限; 日期在真正用到时才校验."""
        require_scope(self.scope)
        if self.known_rev is not None and (type(self.known_rev) is not int or self.known_rev < 0):
            raise SupportError("known_rev must be a nonnegative integer")

    @property
    def day(self) -> str:
        """返回事实有效日 (ISO 日期)."""
        return valid_date(self.valid_at) if self.valid_at else date.today().isoformat()

    @property
    def rev(self) -> int:
        """返回解析时使用的版本上限."""
        return MAX_REV if self.known_rev is None else self.known_rev


@dataclass(frozen=True)
class SupportVerdict:
    """一个节点的判定结果.

    ``visible`` 为假表示节点对该上下文不可见 (不存在、版本尚未到达或不在调用方的
    作用域内), 此时 ``state`` 取撤销作安全缺省, 真正原因看 ``reason``。``groups`` 是
    当前完整的依据组 (成员为节点 ID), ``roots`` 是这些依据的来源根, ``successors`` 是
    取代它的现行断言; 三者都只含调用方作用域内的节点。
    """

    node: str
    state: SupportState
    visible: bool
    reason: str
    groups: tuple[tuple[str, ...], ...] = ()
    roots: tuple[str, ...] = ()
    successors: tuple[str, ...] = ()

    @property
    def current(self) -> bool:
        """是否可作现状交付 (有效, 或带说明的争议)."""
        return self.visible and self.state in CURRENT

    def to_dict(self) -> dict[str, Any]:
        """返回可序列化的判定, 供状态接口与诊断使用."""
        return {
            "node": self.node,
            "state": self.state.value,
            "visible": self.visible,
            "reason": self.reason,
            "groups": [list(group) for group in self.groups],
            "roots": list(self.roots),
            "successors": list(self.successors),
            "current": self.current,
        }


def materialize_citations(db: sqlite3.Connection, scope: str) -> bool:
    """把该 scope 新写入的显式因果引用物化为依赖组; 返回连接是否可写."""
    try:
        index_citations(db, scope)
    except sqlite3.OperationalError as exc:
        if not any(mark in str(exc).lower() for mark in _SOFT_FAILURES):
            raise
        _logger.warning(
            "support citations not materialized", scope=scope, error_type=type(exc).__name__
        )
        return False
    return True


def _verdict(
    node: str,
    intrinsic: Intrinsic,
    state: SupportState,
    complete: Sequence[str],
    groups: Sequence[Group],
    scope: str,
) -> SupportVerdict:
    """把不动点结果整理成对外的判定: 依据与来源根只保留调用方作用域内的节点."""
    if not intrinsic.visible:
        return SupportVerdict(node, SupportState.WITHDRAWN, False, intrinsic.reason)
    # 原因码: 直接撤销与并列矛盾保留自身判定的原因; 登记了依赖的结论报派生结果;
    # 没有登记依赖的节点就是自身判定的原因。
    derived = groups and intrinsic.state not in (SupportState.WITHDRAWN, SupportState.DISPUTED)
    reason = _DERIVED_REASON[state] if derived else intrinsic.reason
    done = [group for group in groups if group.group_id in complete]
    return SupportVerdict(
        node,
        state,
        True,
        reason,
        tuple(
            tuple(member for member in group.premises if node_scope(member) == scope)
            for group in done
        ),
        tuple(
            dict.fromkeys(
                root for group in done for root in group.root if node_scope(root) == scope
            )
        ),
        intrinsic.successors,
    )


def resolve_support(
    db: sqlite3.Connection,
    context: SupportContext,
    nodes: Iterable[str],
) -> dict[str, SupportVerdict]:
    """统一核验: 返回每个节点在该上下文下的状态与可见依据.

    节点用规范 ID 给出 (``Node.fact`` / ``Node.chunk`` 的 ``id``)。不在调用方作用域
    内的节点直接判为不可见, 不读取任何数据。
    """
    ordered = list(dict.fromkeys(as_node(item).id for item in nodes))
    verdicts: dict[str, SupportVerdict] = {
        item: SupportVerdict(item, SupportState.WITHDRAWN, False, SCOPE)
        for item in ordered
        if node_scope(item) != context.scope
    }
    own = [item for item in ordered if item not in verdicts]
    if not own:
        return verdicts
    if context.known_rev is not None and context.rev < history_floor(db, context.scope):
        for item in own:
            verdicts[item] = SupportVerdict(item, SupportState.PENDING, False, "history_unknown")
        return verdicts
    materialize_citations(db, context.scope)
    guard = query_context(context.query) if context.claims else None
    graph = load_graph(db, context.scope, own, context.day, context.rev, guard=guard)
    solved = solve(graph)
    for item in own:
        state, complete = solved[item]
        verdicts[item] = _verdict(
            item, graph.intrinsic[item], state, complete, graph.groups.get(item, ()), context.scope
        )
    observe_count("dmsa.support.resolved", len(own))
    return verdicts


def verdict_for(
    db: sqlite3.Connection,
    scope: str,
    node: str,
    *,
    valid_at: str | None = None,
    known_rev: int | None = None,
    query: str = "",
) -> SupportVerdict:
    """核验单个断言或片段 (其他方向按候选逐条调用时使用); 给了查询原文就带上 01 的语境."""
    key = as_node(node).id
    context = SupportContext(scope, valid_at, known_rev, bool(query), query)
    return resolve_support(db, context, [key])[key]


__all__ = [
    "CURRENT",
    "SupportContext",
    "SupportState",
    "SupportVerdict",
    "materialize_citations",
    "resolve_support",
    "verdict_for",
]
