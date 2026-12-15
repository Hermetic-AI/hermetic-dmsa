"""显式决定账本、增量累加器结果与同步水位的存储读写.

与 :mod:`support_store` (依赖组) 分开: 那边是事实来源 (谁依赖谁), 这边是「结论本身
被显式撤销 / 恢复」的记录, 依赖组的结构变更日志, 以及可以随时重建的缓存和水位。所有
函数都在调用方给定的连接上执行, 不自行提交。
"""

from __future__ import annotations

import sqlite3
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from dmsa.memory.kernel.support_nodes import (
    SupportError,
    dumps_list,
    loads_list,
    node_scope,
    require_scope,
    slots,
)
from dmsa.memory.kernel.support_store import ensure_support_tables

ACTION_WITHDRAW = "withdraw"
ACTION_RESTORE = "restore"
ACTIONS = (ACTION_WITHDRAW, ACTION_RESTORE)


@dataclass(frozen=True)
class CurrentState:
    """增量累加器为一个节点保存的当前坐标结果; 只是可重建的缓存."""

    state: str
    groups: tuple[str, ...]
    intrinsic: str
    computed_rev: int


@dataclass(frozen=True)
class Progress:
    """一个 scope 的水位: 显式引用扫到哪, 累加器同步到哪个版本与哪一天.

    ``synced_rev`` 是增量同步的起点: 版本高于它的账行 (决定、事实、状态、属性、条款)
    都是这次要看的变更。``trust_at`` 是上次同步的时刻 (秒), 切片统计此后有更新的,
    它自己和它承载的原文行都要重判。``node_count`` 是上次同步后图里的节点数。
    ``graph_hash`` 是旧版的结构指纹, 已由结构变更日志取代, 保留只为兼容既有库。
    """

    scanned_rev: int
    synced_rev: int
    synced_day: str
    graph_hash: str = ""
    trust_at: int = 0
    node_count: int = 0


def allocate_revision(db: sqlite3.Connection, scope: str) -> int:
    """为一次不经过 Add 的状态变更分配作用域的新版本号 (口径与写入路径相同).

    版本号按作用域计数: 取请求表与 ``scope_epochs`` 里见过的最大值加一, 并同时推进
    两处, 所以之后的 Add 仍然拿到更大的版本号, 回看 ``known_rev`` 时这次变更前后
    可以精确区分。
    """
    corpus = db.execute("SELECT revision FROM corpus WHERE user_id=?", (scope,)).fetchone()
    epoch = db.execute("SELECT epoch FROM scope_epochs WHERE user_id=?", (scope,)).fetchone()
    revision = max(int(corpus[0]) if corpus else 0, int(epoch[0]) if epoch else 0) + 1
    db.execute(
        "INSERT INTO corpus VALUES(?,?) ON CONFLICT(user_id) "
        "DO UPDATE SET revision=excluded.revision",
        (scope, revision),
    )
    db.execute(
        "INSERT INTO scope_epochs VALUES(?,?) ON CONFLICT(user_id) "
        "DO UPDATE SET epoch=excluded.epoch",
        (scope, revision),
    )
    return revision


def decide(
    db: sqlite3.Connection,
    node: str,
    action: str,
    *,
    revision: int,
    decided_by: str,
    actor: str = "explicit",
) -> int:
    """为「结论本身」追加一条显式撤销或恢复决定, 返回事件序号.

    决定带版本: 撤销自该版本起生效, 恢复自恢复版本起生效, 更早的回看不受影响。
    """
    if action not in ACTIONS:
        raise SupportError("support decision must be withdraw or restore")
    if type(revision) is not int or revision < 0:
        raise SupportError("support decision revision must be a nonnegative integer")
    ensure_support_tables(db)
    scope = require_scope(node_scope(node), "node scope")
    row = db.execute(
        "SELECT COALESCE(MAX(event_seq), -1) FROM support_decisions WHERE user_id=? AND node=?",
        (scope, node),
    ).fetchone()
    seq = int(row[0]) + 1
    db.execute(
        "INSERT INTO support_decisions VALUES(?,?,?,?,?,?,?)",
        (scope, node, seq, revision, action, decided_by, actor),
    )
    return seq


def decisions_at(
    db: sqlite3.Connection, nodes: Sequence[str], known_rev: int
) -> dict[str, str]:
    """返回每个节点在不晚于该版本的最后一条显式决定 (没有则为空).

    节点 ID 自带作用域, 行的 ``user_id`` 必须与之一致才采信, 防止别的作用域里
    同名行的决定串进来。
    """
    if not nodes:
        return {}
    found: dict[str, str] = {}
    rows = db.execute(
        "SELECT user_id,node,action FROM support_decisions "
        f"WHERE node IN ({slots(nodes)}) AND revision<=? ORDER BY node,event_seq",
        (*nodes, int(known_rev)),
    ).fetchall()
    for row in rows:
        if str(row["user_id"]) == node_scope(str(row["node"])):
            found[str(row["node"])] = str(row["action"])
    return found


def current_states(
    db: sqlite3.Connection, scope: str, nodes: Sequence[str]
) -> dict[str, CurrentState]:
    """读取累加器里这些节点的当前结果."""
    if not nodes:
        return {}
    rows = db.execute(
        "SELECT node,state,groups,intrinsic,computed_rev FROM support_current "
        f"WHERE user_id=? AND node IN ({slots(nodes)})",
        (scope, *nodes),
    ).fetchall()
    return {
        str(row["node"]): CurrentState(
            str(row["state"]),
            loads_list(row["groups"]),
            str(row["intrinsic"]),
            int(row["computed_rev"]),
        )
        for row in rows
    }


def write_current(
    db: sqlite3.Connection,
    scope: str,
    revision: int,
    states: Mapping[str, CurrentState],
    *,
    replace: bool = False,
) -> None:
    """写入累加器结果; ``replace`` 时先清空该 scope 的旧结果 (整体重建后使用)."""
    ensure_support_tables(db)
    if replace:
        db.execute("DELETE FROM support_current WHERE user_id=?", (scope,))
    db.executemany(
        "INSERT INTO support_current VALUES(?,?,?,?,?,?) ON CONFLICT(user_id,node) DO UPDATE "
        "SET state=excluded.state,groups=excluded.groups,intrinsic=excluded.intrinsic,"
        "computed_rev=excluded.computed_rev",
        [
            (scope, node, state.state, dumps_list(state.groups), state.intrinsic, revision)
            for node, state in sorted(states.items())
        ],
    )


def read_progress(db: sqlite3.Connection, scope: str) -> Progress | None:
    """读取 scope 的水位; 从未同步过时返回 None."""
    row = db.execute(
        "SELECT scanned_rev,synced_rev,synced_day,graph_hash,trust_at,node_count "
        "FROM support_progress WHERE user_id=?",
        (scope,),
    ).fetchone()
    return (
        Progress(
            int(row[0]), int(row[1]), str(row[2]), str(row[3] or ""), int(row[4]), int(row[5])
        )
        if row
        else None
    )


def write_progress(db: sqlite3.Connection, scope: str, progress: Progress) -> None:
    """写入 scope 的水位行."""
    ensure_support_tables(db)
    db.execute(
        "INSERT INTO support_progress"
        "(user_id,scanned_rev,synced_rev,synced_day,graph_hash,trust_at,node_count) "
        "VALUES(?,?,?,?,?,?,?) ON CONFLICT(user_id) DO UPDATE SET "
        "scanned_rev=excluded.scanned_rev,synced_rev=excluded.synced_rev,"
        "synced_day=excluded.synced_day,graph_hash=excluded.graph_hash,"
        "trust_at=excluded.trust_at,node_count=excluded.node_count",
        (
            scope,
            progress.scanned_rev,
            progress.synced_rev,
            progress.synced_day,
            progress.graph_hash,
            progress.trust_at,
            progress.node_count,
        ),
    )


def pending_edits(db: sqlite3.Connection, scope: str) -> tuple[str, ...]:
    """返回结构变更日志里尚未被同步消费的组号."""
    return tuple(
        str(row[0])
        for row in db.execute("SELECT group_id FROM support_edits WHERE user_id=?", (scope,))
    )


def clear_edits(db: sqlite3.Connection, scope: str) -> None:
    """清掉该 scope 已消费的结构变更日志 (与同步结果同一事务)."""
    db.execute("DELETE FROM support_edits WHERE user_id=?", (scope,))


__all__ = [
    "ACTIONS",
    "ACTION_RESTORE",
    "ACTION_WITHDRAW",
    "CurrentState",
    "Progress",
    "allocate_revision",
    "clear_edits",
    "current_states",
    "decide",
    "decisions_at",
    "pending_edits",
    "read_progress",
    "write_current",
    "write_progress",
]
