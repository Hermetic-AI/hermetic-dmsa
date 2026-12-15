"""依赖图的下游反查: 谁把某个节点当作前提或来源根.

增量同步从一个变了的节点出发找它的下游闭包, 不能把整张图读进内存: 前提方向查
``support_members`` 的索引; 前提之外的来源根原本只存在依赖组的 ``root`` 列里 (JSON
列表, 没法按根查), 所以由同步按组维护一张反查表 ``support_roots`` —— 结构变更日志里
的组在同步时刷新, 整体重算时整表重建。来源根失效要传到结论 (同源的转述不算独立
支持), 漏掉这张表就会漏传。所有函数都在调用方给定的连接上执行, 只读 (``link_roots``
除外)。
"""

from __future__ import annotations

import sqlite3
from collections.abc import Sequence

from dmsa.memory.kernel.support_nodes import slots
from dmsa.memory.kernel.support_store import visible_sql

# 一条 SQL 里最多放多少个绑定参数之前的批量大小。
BATCH = 500
# 反查表: 表名 → 存放被引用节点的列。
_TABLES = (("support_members", "premise"), ("support_roots", "root"))


def dependents(
    db: sqlite3.Connection, scope: str, nodes: Sequence[str], known_rev: int
) -> set[str]:
    """返回把这些节点当作前提或来源根的可见结论, 即下游一步.

    两个方向都走索引, 成本只与这些节点的下游有关, 与整张图的大小无关。
    """
    found: set[str] = set()
    items = sorted(set(nodes))
    for table, column in _TABLES:
        for index in range(0, len(items), BATCH):
            window = items[index : index + BATCH]
            rows = db.execute(
                # CROSS JOIN 固定以被引用节点的反查表为外层: 否则规划器会从依赖组表
                # 整表出发, 每次查询都扫一遍全部依赖组。
                f"SELECT DISTINCT g.conclusion FROM {table} m CROSS JOIN support_groups g "
                "ON g.user_id=m.user_id AND g.group_id=m.group_id "
                f"WHERE m.user_id=? AND m.{column} IN ({slots(window)}) "
                f"AND {visible_sql(known_rev)}",
                (scope, *window),
            ).fetchall()
            found.update(str(row[0]) for row in rows)
    return found


def referenced(db: sqlite3.Connection, scope: str, node: str, known_rev: int) -> str:
    """这个节点在可见依赖里扮演的角色: 空串 (已无人引用)、``premise`` 或 ``conclusion``."""
    row = db.execute(
        "SELECT 1 FROM support_groups g WHERE g.user_id=? AND g.conclusion=? "
        f"AND {visible_sql(known_rev)} LIMIT 1",
        (scope, node),
    ).fetchone()
    if row:
        return "conclusion"
    for table, column in _TABLES:
        row = db.execute(
            f"SELECT 1 FROM {table} m CROSS JOIN support_groups g "
            "ON g.user_id=m.user_id AND g.group_id=m.group_id "
            f"WHERE m.user_id=? AND m.{column}=? AND {visible_sql(known_rev)} LIMIT 1",
            (scope, node),
        ).fetchone()
        if row:
            return "premise"
    return ""


def link_roots(
    db: sqlite3.Connection, scope: str, group_ids: Sequence[str] = ()
) -> None:
    """按依赖组当前的 ``root`` 刷新来源根反查表; 不给组号时刷新整个 scope."""
    windows = [group_ids[index : index + BATCH] for index in range(0, len(group_ids), BATCH)]
    if not windows:
        db.execute("DELETE FROM support_roots WHERE user_id=?", (scope,))
        windows = [()]
    for window in windows:
        if window:
            db.execute(
                f"DELETE FROM support_roots WHERE user_id=? AND group_id IN ({slots(window)})",
                (scope, *window),
            )
        scoped = f"g.group_id IN ({slots(window)}) AND " if window else ""
        db.execute(
            "INSERT INTO support_roots SELECT g.user_id, r.value, g.group_id "
            f"FROM support_groups g, json_each(g.root) r WHERE g.user_id=? AND {scoped}g.root<>''",
            (scope, *window),
        )


__all__ = ["dependents", "link_roots", "referenced"]
