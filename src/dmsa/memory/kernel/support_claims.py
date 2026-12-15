"""闸门的输入侧: 找出候选切片里哪些原文行需要做有效性核对.

一条切片只核对它承载的**断言行**, 其余原文行 (代码、寒暄、描述) 不参与:

- 事实行: 事实索引 (``temporal_facts``) 收录的正文;
- 01 登记过断言的行 (条件化更新开关打开时): 多数条件句进不了事实索引, 只在 01 的账本里;
- 自述有效期的行: 正文自己写明「适用到哪一天为止」(:mod:`support_validity`);
- 条款行与状态行: :mod:`support_rules` 的文法识别出来的行;
- 单值属性的陈述行: 「某主体的某项属性是多少」(:mod:`support_property_grammar`);
- 依赖图里的原文行: 登记过依赖的结论与前提 (因果引用), 以及被显式撤销或恢复过的行;
  引用行跟着它的结论行走。

作用域里既没有依赖登记、状态行与显式决定时, 除自述有效期外只认事实行 —— 不做文法
识别; 候选切片里既没有事实行 (或 01 的断言) 也没有日期样记号时不读正文, 所以纯代码
语料只多付两次索引查询。
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

from dmsa.memory.kernel.support_citations import citation_clauses
from dmsa.memory.kernel.support_nodes import Node, claim_key, slots
from dmsa.memory.kernel.support_property_grammar import property_statement
from dmsa.memory.kernel.support_revision import managed_bodies
from dmsa.memory.kernel.support_rules import (
    is_prose,
    line_offsets,
    provision,
    status_statement,
)
from dmsa.memory.kernel.support_state import materialize_citations
from dmsa.memory.kernel.support_validity import DATE_LIKES, validity_window

BATCH = 400


@dataclass(frozen=True)
class Layout:
    """切片在消息里的位置: 只取定位列, 不取正文."""

    message_id: str
    start: int
    end: int
    role: str


def layout_of(db: sqlite3.Connection, scope: str, ids: Sequence[str]) -> dict[str, Layout]:
    """读取这些切片在消息里的位置."""
    rows = db.execute(
        "SELECT c.id,c.message_id,c.start,c.end,c.role FROM chunks c "
        f"WHERE c.user_id=? AND c.id IN ({slots(ids)})",
        (scope, *ids),
    ).fetchall()
    return {
        str(row["id"]): Layout(
            str(row["message_id"]), int(row["start"]), int(row["end"]), str(row["role"])
        )
        for row in rows
    }


def _inside(layout: Mapping[str, Layout], content: Mapping[str, str]) -> dict[str, list[str]]:
    """返回每个切片完整承载的行 (行整体落在切片区间内才算)."""
    lines = {mid: line_offsets(text) for mid, text in content.items()}
    return {
        item: [
            text
            for start, end, text in lines.get(place.message_id, ())
            if text and start >= place.start and end <= place.end
        ]
        for item, place in layout.items()
    }


def _facts(db: sqlite3.Connection, scope: str, mids: Sequence[str]) -> dict[str, set[str]]:
    """返回每条消息里被事实索引收录的正文."""
    bodies: dict[str, set[str]] = {}
    if not mids:
        return bodies
    for row in db.execute(
        f"SELECT mid,body FROM temporal_facts WHERE user_id=? AND mid IN ({slots(mids)})",
        (scope, *mids),
    ).fetchall():
        bodies.setdefault(str(row["mid"]), set()).add(str(row["body"]))
    return bodies


def _indexed(db: sqlite3.Connection, scope: str) -> set[str]:
    """返回作用域里会影响行判定的登记: 依赖登记、状态行与显式决定, 有则记其标记."""
    return {
        mark
        for mark, table in (
            ("groups", "support_groups"),
            ("status", "support_status"),
            ("properties", "support_properties"),
            ("decisions", "support_decisions"),
        )
        if db.execute(f"SELECT 1 FROM {table} WHERE user_id=? LIMIT 1", (scope,)).fetchone()
    }


def _dated(db: sqlite3.Connection, scope: str, ids: Sequence[str]) -> set[str]:
    """返回正文里带日期样记号的切片 (只做 SQL 预筛, 不取正文): 只有它们可能自述有效期."""
    found: set[str] = set()
    for index in range(0, len(ids), BATCH):
        window = ids[index : index + BATCH]
        likes = " OR ".join("text LIKE ?" for _ in DATE_LIKES)
        found.update(
            str(row[0])
            for row in db.execute(
                f"SELECT id FROM chunks WHERE user_id=? AND id IN ({slots(window)}) "
                f"AND ({likes})",
                (scope, *window, *DATE_LIKES),
            ).fetchall()
        )
    return found


# 依赖图与显式决定里出现过的节点: 结论、前提, 以及被显式撤销或恢复过的节点。
_ANCHORED = (
    ("support_groups", "conclusion"),
    ("support_members", "premise"),
    ("support_decisions", "node"),
)


def _anchored(db: sqlite3.Connection, scope: str, nodes: Iterable[str]) -> set[str]:
    """返回这些节点里在依赖图或显式决定账本里登记过的 (前提行也可能被单独撤销)."""
    ids = list(dict.fromkeys(nodes))
    found: set[str] = set()
    for index in range(0, len(ids), BATCH):
        window = ids[index : index + BATCH]
        for table, column in _ANCHORED:
            rows = db.execute(
                f"SELECT {column} FROM {table} WHERE user_id=? AND {column} IN "
                f"({slots(window)})",
                (scope, *window),
            )
            found.update(str(row[0]) for row in rows)
    return found


def _is_claim(
    text: str,
    indexed_claim: bool,
    node: str,
    anchored: set[str],
    indexed: set[str],
    dated: bool = False,
) -> bool:
    """这一行是否参与核对.

    事实行与 01 登记的断言行总是参与; 其余行须在依赖图或决定账本里登记过, 或是自述
    有效期的行 (只在带日期样记号的切片里识别), 或是条款行、状态行。
    """
    if indexed_claim or node in anchored:
        return True
    if not is_prose(text):
        return False
    if dated and validity_window(text) is not None:
        return True
    if "properties" in indexed and property_statement(text) is not None:
        return True
    return "status" in indexed and (
        provision(text) is not None or status_statement(text) is not None
    )


def claims_in(
    db: sqlite3.Connection,
    scope: str,
    layout: Mapping[str, Layout],
    ids: Sequence[str],
    *,
    claims: bool = False,
) -> tuple[dict[str, list[str]], dict[tuple[str, str], str]]:
    """找出这些切片承载的断言行.

    返回 (切片 → 行文字, (切片, 行文字) → 节点 ID)。调用前先把新写入的因果引用与
    状态行物化好, 否则刚写入的取消要等到下一次读取才会生效。``claims`` 为真时
    (条件化更新开关打开) 01 登记过断言的行也参与核对。
    """
    if not ids:
        return {}, {}
    mids = sorted({layout[item].message_id for item in ids})
    facts = _facts(db, scope, mids)
    managed = managed_bodies(db, scope, mids) if claims else {}
    materialize_citations(db, scope)
    indexed = _indexed(db, scope)
    dated = _dated(db, scope, list(ids))
    inside: dict[str, list[str]] = {item: [] for item in ids}
    # 消息里有事实行或 01 的断言, 切片带日期样记号, 或作用域里有依赖 / 状态 / 决定登记时,
    # 才读正文按行核对。
    if indexed or dated or any(facts.values()) or any(managed.values()):
        content = {
            str(row["id"]): str(row["content"])
            for row in db.execute(
                f"SELECT id,content FROM messages WHERE id IN ({slots(mids)})", tuple(mids)
            ).fetchall()
        }
        inside = _inside(layout, content)
    nodes: dict[tuple[str, str], str] = {}
    for item in ids:
        mid = layout[item].message_id
        for text in inside[item]:
            nodes[item, text] = (
                Node.fact(scope, mid, text).id
                if text in facts.get(mid, set())
                else Node.line(scope, mid, text).id
            )
    anchored = _anchored(db, scope, nodes.values()) if indexed else set()
    # 事实行与 01 的断言行按定位键比对 (句末标点有无不算两条)。
    known = {
        mid: {claim_key(mid, text)[1] for text in bodies} | managed.get(mid, set())
        for mid, bodies in facts.items()
    }
    for mid, bodies in managed.items():
        known.setdefault(mid, set()).update(bodies)
    claims_found: dict[str, list[str]] = {}
    for (item, text), node in nodes.items():
        mid = layout[item].message_id
        if _is_claim(
            text,
            claim_key(mid, text)[1] in known.get(mid, ()),
            node,
            anchored,
            indexed,
            item in dated,
        ):
            claims_found.setdefault(item, []).append(text)
    if "groups" in indexed:
        _attach_citations(claims_found, nodes, inside)
    return claims_found, nodes


def _attach_citations(
    claims: dict[str, list[str]], nodes: dict[tuple[str, str], str], inside: Mapping[str, list[str]]
) -> None:
    """让因果引用行与它的结论行同进退: 结论不作现状时, 单独一句「这是因为」也不交付.

    引用行依附于同一切片里它上面最近的一条断言行; 上面没有断言行时保持原样。
    """
    for item, lines in inside.items():
        anchor: str | None = None
        for text in lines:
            if not citation_clauses(text):
                if text in claims.get(item, ()):
                    anchor = text
                continue
            if anchor is not None and text not in claims.get(item, ()):
                nodes[item, text] = nodes[item, anchor]
                claims.setdefault(item, []).append(text)


__all__ = ["Layout", "claims_in", "layout_of"]
