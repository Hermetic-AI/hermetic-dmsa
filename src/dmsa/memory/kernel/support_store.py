"""依赖组的存储读写与按 scope 清理.

依赖组是事实来源 (谁依赖谁), 与 :mod:`support_progress_store` 里的决定账本、累加器
缓存分开存放。所有函数都在调用方给定的连接上执行, 不自行提交; 需要落盘的调用方
负责事务。``known_rev`` 一律是已知版本上限: 边自 ``known_rev`` 起可见,
``revoked_rev`` 起不可见。
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace

from dmsa.memory.kernel.support_nodes import dumps_list, loads_list, slots
from dmsa.memory.kernel.support_schema import SUPPORT_SCHEMA, SUPPORT_SCOPE_TABLES

# revoked_rev 的取值: -1 表示这条边尚未撤销 (右开区间无上界)。
UNREVOKED = -1


@dataclass(frozen=True)
class Group:
    """一条完整理由: 组内成员全部必需, 同一结论的多个组之间任选一组完整."""

    group_id: str
    conclusion: str
    premises: tuple[str, ...]
    origin: str
    root: tuple[str, ...]
    known_rev: int
    revoked_rev: int = UNREVOKED

    @property
    def extra_roots(self) -> tuple[str, ...]:
        """不属于本组成员的来源根.

        转述与原件共用一个来源根时, 原件失效后转述不能单独支撑: 这样的组只有在根仍然
        有效时才可用 (判定见 :mod:`support_eval` 与 :mod:`support_rebuild`)。缺省的根就是
        前提本身, 此时没有额外的约束。
        """
        return tuple(item for item in self.root if item not in self.premises)


def ensure_support_tables(db: sqlite3.Connection) -> None:
    """确保证据状态表存在; 已就绪时只做一次只读探测.

    经 :class:`CodingStore` 打开的库在建库脚本里已经建好这些表, 所以这里只在
    直接拿着裸连接调用、或库是按更早的表结构建的时候才会真正建表。建表脚本会隐式
    提交, 不能在外层事务里跑, 因此先探测再决定。探测的是最后加入的属性陈述索引:
    补建它之后把扫描水位退回起点, 让已扫过的消息重扫一遍以补齐状态行。
    """
    present = db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='support_properties'"
    ).fetchone()
    if present is None:
        db.executescript(SUPPORT_SCHEMA)
        db.execute("UPDATE support_progress SET scanned_rev=-1 WHERE scanned_rev>=0")


def scope_revision(db: sqlite3.Connection, scope: str) -> int:
    """返回作用域当前写入版本.

    正常取 ``scope_epochs``; 只建了表结构、没有走过写入链路的库 (单元测试里直接
    调索引函数) 没有这一行, 退回请求表与事实表里见过的最大版本。
    """
    row = db.execute("SELECT epoch FROM scope_epochs WHERE user_id=?", (scope,)).fetchone()
    if row is not None:
        return int(row[0])
    for table in ("requests", "temporal_facts"):
        found = db.execute(
            f"SELECT MAX(revision) FROM {table} WHERE user_id=?", (scope,)
        ).fetchone()
        if found is not None and found[0] is not None:
            return int(found[0])
    return 0


def _visible(known_rev: int) -> str:
    """返回「边在该版本可见」的 SQL 条件 (左闭右开)."""
    bound = int(known_rev)
    return f"g.known_rev<={bound} AND (g.revoked_rev<0 OR g.revoked_rev>{bound})"


def insert_group(
    db: sqlite3.Connection, scope: str, group: Group, evidence: Sequence[str] = ()
) -> bool:
    """写入一个依赖组及其成员; 同一组号重复登记时保持原样, 返回是否新增."""
    ensure_support_tables(db)
    cur = db.execute(
        "INSERT OR IGNORE INTO support_groups(user_id,group_id,conclusion,origin,root,evidence,"
        "known_rev,revoked_rev) VALUES(?,?,?,?,?,?,?,?)",
        (
            scope,
            group.group_id,
            group.conclusion,
            group.origin,
            dumps_list(group.root),
            dumps_list(evidence),
            group.known_rev,
            group.revoked_rev,
        ),
    )
    if cur.rowcount == 0:
        return False
    db.executemany(
        "INSERT OR IGNORE INTO support_members VALUES(?,?,?,?)",
        [
            (scope, group.group_id, premise, ordinal)
            for ordinal, premise in enumerate(group.premises)
        ],
    )
    return True


def _row_group(row: sqlite3.Row, premises: Sequence[str]) -> Group:
    return Group(
        str(row["group_id"]),
        str(row["conclusion"]),
        tuple(premises),
        str(row["origin"]),
        loads_list(row["root"]),
        int(row["known_rev"]),
        int(row["revoked_rev"]),
    )


def groups_of(
    db: sqlite3.Connection, scope: str, conclusions: Sequence[str], known_rev: int
) -> dict[str, list[Group]]:
    """返回这些结论在该版本可见的依赖组, 按组号排序."""
    if not conclusions:
        return {}
    rows = db.execute(
        "SELECT g.group_id,g.conclusion,g.origin,g.root,g.known_rev,g.revoked_rev,m.premise "
        "FROM support_groups g LEFT JOIN support_members m "
        "ON m.user_id=g.user_id AND m.group_id=g.group_id "
        f"WHERE g.user_id=? AND g.conclusion IN ({slots(conclusions)}) AND {_visible(known_rev)} "
        "ORDER BY g.conclusion,g.group_id,m.ordinal",
        (scope, *conclusions),
    ).fetchall()
    found: dict[str, list[Group]] = {}
    members: dict[str, list[str]] = {}
    for row in rows:
        group_id = str(row["group_id"])
        if row["premise"] is not None:
            members.setdefault(group_id, []).append(str(row["premise"]))
        bucket = found.setdefault(str(row["conclusion"]), [])
        if not bucket or bucket[-1].group_id != group_id:
            bucket.append(_row_group(row, ()))
    for buckets in found.values():
        for index, group in enumerate(buckets):
            buckets[index] = replace(group, premises=tuple(members.get(group.group_id, ())))
    return found


def all_groups(db: sqlite3.Connection, scope: str, known_rev: int) -> list[Group]:
    """返回 scope 内该版本可见的全部依赖组 (整图重算与累加器使用)."""
    rows = db.execute(
        "SELECT g.group_id,g.conclusion,g.origin,g.root,g.known_rev,g.revoked_rev "
        f"FROM support_groups g WHERE g.user_id=? AND {_visible(known_rev)} "
        "ORDER BY g.conclusion,g.group_id",
        (scope,),
    ).fetchall()
    ids = [str(row["group_id"]) for row in rows]
    premises: dict[str, list[str]] = {}
    for index in range(0, len(ids), 500):
        window = ids[index : index + 500]
        for member in db.execute(
            "SELECT group_id,premise FROM support_members "
            f"WHERE user_id=? AND group_id IN ({slots(window)}) ORDER BY ordinal",
            (scope, *window),
        ):
            premises.setdefault(str(member["group_id"]), []).append(str(member["premise"]))
    return [_row_group(row, premises.get(str(row["group_id"]), ())) for row in rows]


def graph_digest(groups: Iterable[Group]) -> str:
    """返回可见依赖图的结构摘要; 结构变化时累加器需要整体复核结论节点."""
    return "|".join(
        f"{g.group_id}>{','.join(g.premises)}@{g.known_rev}:{g.revoked_rev}"
        for g in sorted(groups, key=lambda item: item.group_id)
    )


def clear_support(db: sqlite3.Connection, scope: str) -> None:
    """在调用方事务内清理该 scope 的依赖、累加器与事实状态事件; 表不存在时跳过."""
    present = {
        str(row[0])
        for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")
    }
    for table in SUPPORT_SCOPE_TABLES:
        if table in present:
            db.execute(f"DELETE FROM {table} WHERE user_id=?", (scope,))


__all__ = [
    "UNREVOKED",
    "Group",
    "all_groups",
    "clear_support",
    "ensure_support_tables",
    "graph_digest",
    "groups_of",
    "insert_group",
    "scope_revision",
]
