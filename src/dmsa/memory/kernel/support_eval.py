"""证据状态的判定内核 (纯逻辑): 自身判定、同键现行断言与依赖图的最小不动点.

一条节点的状态由两部分决定:

- **自身判定** (intrinsic): 不看依赖图。事实看事件账本、有效期与同键的现行断言;
  切片看在该版本是否可见以及信任状态 (淘汰 / 争议)。
- **派生判定**: 登记了依赖组的节点, 组内成员全部「有效」才算一组完整; 有完整组即
  有效, 没有完整组但有一组成员「有效或争议」则为争议, 否则待补。自身已是撤销或
  争议的节点不再看依赖组 —— 直接撤销与并列矛盾优先于派生支持, 未显式恢复不会
  被依赖组救活。

整张图取最小不动点: 结论初值取「待补」, 所以循环引用不能自证; 只要有独立的外部
根, 环上的合法分支仍能被救活。本模块只做判定; 除切片信任状态的一次批量读取外不碰
数据库, 依赖邻域的加载在 :mod:`support_load`。
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import Enum

from dmsa.memory.coding.trust import STATE_DISPUTED, STATE_EVICTED
from dmsa.memory.coding.trust_store import states_map
from dmsa.memory.kernel.support_nodes import ClaimRules, Node, claim_reason, slots
from dmsa.memory.kernel.support_progress_store import ACTION_WITHDRAW
from dmsa.memory.kernel.support_store import Group

# 版本上限的「无界」取值: 调用方没有给出已知版本时使用。
MAX_REV = 2**63 - 1
# 事实在事件账本里仍可支撑派生的两种状态 (其余为 revoked / stale / uncertain)。
SUPPORTING = ("active", "recomputed")
# 自身判定的原因码: 前三个表示节点在该版本不可见。
UNKNOWN = "unknown"
NOT_KNOWN = "not_known_yet"
SCOPE = "scope"
CLAIM = "claim_unavailable"
LIMIT = "limit"


class SupportState(str, Enum):
    """证据的四种状态; 有效与争议可作现状交付 (争议须带说明), 后两种只留作历史."""

    SUPPORTED = "supported"
    PENDING = "pending"
    DISPUTED = "disputed"
    WITHDRAWN = "withdrawn"


@dataclass(frozen=True)
class Intrinsic:
    """节点不看依赖图时的自身判定; ``successors`` 是取代它的现行断言."""

    state: SupportState
    visible: bool = True
    reason: str = ""
    successors: tuple[str, ...] = ()


@dataclass(frozen=True)
class FactRow:
    """``temporal_facts`` 的一行及其在指定版本的状态."""

    mid: str
    body: str
    subject: str
    relation: str
    value: str
    valid_from: str
    valid_until: str
    revision: int
    state: str

    @property
    def node(self) -> tuple[str, str]:
        """返回 (消息 ID, 正文) 定位."""
        return self.mid, self.body


@dataclass
class Graph:
    """一次解析用到的依赖邻域."""

    intrinsic: dict[str, Intrinsic] = field(default_factory=dict)
    groups: dict[str, list[Group]] = field(default_factory=dict)


def in_effect(row: FactRow, day: str) -> bool:
    """事实在 ``day`` 是否处于有效期内 (左闭右开, 空串表示无界)."""
    return (not row.valid_from or row.valid_from <= day) and (
        not row.valid_until or row.valid_until > day
    )


def key_winners(
    rows: Iterable[FactRow], day: str, rev: int
) -> tuple[frozenset[tuple[str, str]], frozenset[str]]:
    """同一键在 ``day``、已知版本 ``rev`` 下的现行断言.

    只看该版本已经写入、处于有效期内且状态可用的断言, 取生效日与版本最新的那一档的
    取值 —— 与既有事实视图的口径一致: 时间串行的计划迁移由生效日决定先后; 同一
    生效日、同一版本的不同取值并列保留, 调用方据此判为争议。**现行与否按取值算**:
    与最高档取值一致的复述全部仍是现行, 只有取值已被换掉的陈述才算被取代。后来才
    写入的断言不参与当时的判定, 否则回看历史时会把旧值误判成「已被取代」。
    """
    live = [
        row
        for row in rows
        if row.revision <= rev and row.state in SUPPORTING and in_effect(row, day)
    ]
    if not live:
        return frozenset(), frozenset()
    top = max((row.valid_from, row.revision) for row in live)
    values = frozenset(row.value for row in live if (row.valid_from, row.revision) == top)
    return frozenset(row.node for row in live if row.value in values), values


def fact_intrinsics(
    nodes: Sequence[tuple[str, Node]],
    rows: Mapping[tuple[str, str], FactRow],
    families: Mapping[tuple[str, str], list[FactRow]],
    day: str,
    rev: int,
    decisions: Mapping[str, str],
    claims: ClaimRules | None = None,
) -> dict[str, Intrinsic]:
    """计算事实节点的自身判定: 可见性, 撤销, 01 的可见断言, 有效期, 同键现行, 最后争议."""
    withdrawn, pending = SupportState.WITHDRAWN, SupportState.PENDING
    winners = {key: key_winners(members, day, rev) for key, members in families.items()}
    found: dict[str, Intrinsic] = {}
    for item, node in nodes:
        row = rows.get((node.key, node.body))
        hidden = claims.hidden_of(*row.node) if claims is not None and row is not None else None
        if row is None:
            found[item] = Intrinsic(withdrawn, False, UNKNOWN)
        elif row.revision > rev:
            found[item] = Intrinsic(withdrawn, False, NOT_KNOWN)
        elif decisions.get(item) == ACTION_WITHDRAW:
            found[item] = Intrinsic(withdrawn, True, ACTION_WITHDRAW)
        elif row.state == "revoked":
            found[item] = Intrinsic(withdrawn, True, "revoked")
        elif hidden is not None:
            found[item] = Intrinsic(withdrawn, True, hidden[0], hidden[1])
        elif row.state == "stale":
            found[item] = Intrinsic(pending, True, "support_lost")
        elif row.state == "uncertain":
            found[item] = Intrinsic(pending, True, "weak_support_only")
        elif not in_effect(row, day):
            found[item] = Intrinsic(withdrawn, True, "outside_validity")
        elif claims is not None and claims.is_conditional(*row.node):
            # 带条件的断言各有适用范围: 01 判它在此坐标可见, 就不被同键的另一取值取代。
            found[item] = Intrinsic(
                SupportState.SUPPORTED, True, claim_reason(row.node, claims)
            )
        else:
            current, values = winners.get((row.subject, row.relation), (frozenset(), frozenset()))
            successors = tuple(
                Node.fact(node.scope, mid, body).id for mid, body in sorted(current)
            )
            if row.node not in current:
                found[item] = Intrinsic(withdrawn, True, "superseded", successors)
            elif len(values) > 1:
                found[item] = Intrinsic(SupportState.DISPUTED, True, "conflict", successors)
            else:
                found[item] = Intrinsic(
                    SupportState.SUPPORTED, True, claim_reason(row.node, claims)
                )
    return found


def chunk_intrinsics(
    db: sqlite3.Connection,
    nodes: Sequence[tuple[str, Node]],
    owner: str,
    rev: int,
    decisions: Mapping[str, str],
) -> dict[str, Intrinsic]:
    """计算切片节点的自身判定: 可见性与信任状态, 按切片自己的作用域批量读取.

    ``owner`` 是调用方作用域: 属于它的切片受 ``rev`` 约束; 别的作用域的切片只会
    作为迁移账本的来源出现, 不带版本上限 (来源必然早于迁移写入)。
    """
    found: dict[str, Intrinsic] = {}
    by_scope: dict[str, list[tuple[str, Node]]] = {}
    for item, node in nodes:
        by_scope.setdefault(node.scope, []).append((item, node))
    for scope, members in by_scope.items():
        ids = [node.key for _, node in members]
        rows = db.execute(
            "SELECT c.id,r.revision FROM chunks c "
            "JOIN requests r ON r.user_id=c.user_id AND r.request_id=c.request_id "
            f"WHERE c.user_id=? AND c.id IN ({slots(ids)})",
            (scope, *ids),
        ).fetchall()
        revisions = {str(row["id"]): int(row["revision"]) for row in rows}
        trust = states_map(db, scope, ids)
        for item, node in members:
            if decisions.get(item) == ACTION_WITHDRAW:
                found[item] = Intrinsic(SupportState.WITHDRAWN, True, ACTION_WITHDRAW)
            elif node.key not in revisions:
                found[item] = Intrinsic(SupportState.WITHDRAWN, False, UNKNOWN)
            elif revisions[node.key] > (rev if scope == owner else MAX_REV):
                found[item] = Intrinsic(SupportState.WITHDRAWN, False, NOT_KNOWN)
            elif trust.get(node.key) == STATE_EVICTED:
                found[item] = Intrinsic(SupportState.WITHDRAWN, True, "evicted")
            elif trust.get(node.key) == STATE_DISPUTED:
                found[item] = Intrinsic(SupportState.PENDING, True, "contradicted")
            else:
                found[item] = Intrinsic(SupportState.SUPPORTED, True, "root")
    return found


def usable(group: Group, states: Mapping[str, SupportState]) -> bool:
    """这一组的来源根是否仍然成立.

    与前提同源的转述不算独立支持: 组声明了前提之外的来源根时, 根不再有效的组既不能
    让结论有效, 也不能让它构成争议。
    """
    return all(states.get(root) == SupportState.SUPPORTED for root in group.extra_roots)


def derive(
    node: str, graph: Graph, states: Mapping[str, SupportState]
) -> tuple[SupportState, tuple[str, ...]]:
    """按组重算一个节点, 返回状态与当前完整的组号; 只改受影响的交集."""
    intrinsic = graph.intrinsic[node]
    if intrinsic.state in (SupportState.WITHDRAWN, SupportState.DISPUTED):
        return intrinsic.state, ()
    registered = graph.groups.get(node)
    if not registered:
        return intrinsic.state, ()
    groups = [group for group in registered if usable(group, states)]
    complete = tuple(
        group.group_id
        for group in groups
        if all(states.get(member) == SupportState.SUPPORTED for member in group.premises)
    )
    if complete:
        return SupportState.SUPPORTED, complete
    contested = any(
        all(
            states.get(member) in (SupportState.SUPPORTED, SupportState.DISPUTED)
            for member in group.premises
        )
        for group in groups
    )
    return (SupportState.DISPUTED, ()) if contested else (SupportState.PENDING, ())


def solve(graph: Graph) -> dict[str, tuple[SupportState, tuple[str, ...]]]:
    """求依赖邻域的最小不动点: 结论初值取待补, 反复按组重算直到不再变化."""
    supported, pending = SupportState.SUPPORTED, SupportState.PENDING
    # 结论初值取待补: 自身有效或待补的结论都要等依赖组给出结果。
    states = {
        node: (
            pending if graph.groups.get(node) and item.state in (supported, pending) else item.state
        )
        for node, item in graph.intrinsic.items()
    }
    result: dict[str, tuple[SupportState, tuple[str, ...]]] = {}
    conclusions = [node for node in graph.intrinsic if graph.groups.get(node)]
    changed = True
    while changed:
        changed = False
        for node in conclusions:
            outcome = derive(node, graph, states)
            if result.get(node) != outcome:
                result[node] = outcome
                states[node] = outcome[0]
                changed = True
    return {node: result.get(node, (states[node], ())) for node in graph.intrinsic}
