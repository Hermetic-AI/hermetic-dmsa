"""属性陈述的索引: 把单值属性的陈述行按写入版本与生效日登记, 供判定读取.

文法在 :mod:`support_property_grammar`。陈述行在扫描显式引用的同一趟里登记 (只有证据
状态层的读取、同步才会触发扫描), 重复扫描幂等。同一 (主体, 属性) 在某版本、某有效日下
的最新一档取值由 :func:`current_properties` 给出: 有了这一整档, 判定
(:mod:`support_lines`) 才能区分「取值被后来的陈述换掉」与「同一版本里并列的不同取值」。
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass

from dmsa.memory.kernel.support_nodes import Node
from dmsa.memory.kernel.support_property_grammar import property_statement

# 同一 (主体, 属性) 在最新一档里最多读多少行: 超出说明同一版本里并列了大量不同取值。
TOP_ROWS = 64


@dataclass(frozen=True)
class CurrentProperty:
    """最新一档取值里的一行: 陈述节点、取值与写入版本."""

    node: str
    value: str
    revision: int


def index_properties(
    db: sqlite3.Connection, scope: str, mid: str, content: str, revision: int
) -> int:
    """把一条使用者消息里的属性陈述登记进索引, 返回新增行数 (重复扫描幂等)."""
    added = 0
    for line in content.splitlines():
        text = line.strip()
        stated = property_statement(text)
        if stated is None:
            continue
        cursor = db.execute(
            "INSERT OR IGNORE INTO support_properties VALUES(?,?,?,?,?,?,?)",
            (
                scope,
                Node.line(scope, mid, text).id,
                stated.subject,
                stated.relation,
                stated.value,
                revision,
                stated.effective,
            ),
        )
        added += cursor.rowcount > 0
    return added


def current_properties(
    db: sqlite3.Connection, scope: str, subject: str, relation: str, day: str, rev: int
) -> tuple[CurrentProperty, ...]:
    """返回该 (主体, 属性) 不晚于版本 ``rev``、在有效日 ``day`` 已生效的最新一档取值.

    一档是写入版本最高的那一批陈述; 没写生效日的陈述在任何有效日都成立。没有则为空元组。
    """
    rows = db.execute(
        "SELECT node,value,revision FROM support_properties WHERE user_id=? AND subject=? "
        "AND relation=? AND revision<=? AND (effective='' OR effective<=?) "
        f"ORDER BY revision DESC,node LIMIT {TOP_ROWS}",
        (scope, subject, relation, rev, day),
    ).fetchall()
    if not rows:
        return ()
    top = int(rows[0]["revision"])
    return tuple(
        CurrentProperty(str(row["node"]), str(row["value"]), int(row["revision"]))
        for row in rows
        if int(row["revision"]) == top
    )


__all__ = ["TOP_ROWS", "CurrentProperty", "current_properties", "index_properties"]
