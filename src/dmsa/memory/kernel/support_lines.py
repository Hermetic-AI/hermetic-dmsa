"""原文行节点的自身判定: 可见性 → 显式撤销 → 切片信任 → 01 的可见断言 → 主体状态与有效期.

判定顺序与事实一致 (:func:`dmsa.memory.kernel.support_eval.fact_intrinsics`), 只是
「事件账本 / 有效期 / 同键现行」换成了 :mod:`support_rules` 的主体状态与
:mod:`support_validity` 的自述有效期:

- 状态行: 自己仍是该主体的最新状态才有效, 否则已被更新的状态行取代;
- 条款行: 主体已被取消即撤销, 取代它的是那条状态行; 主体恢复或从未被取消则有效;
- 自述有效期的行: 写明的窗口已过 (或尚未开始) 即不作现状;
- 单值属性的陈述行: 同一 (主体, 属性) 已有更新的不同取值即被取代, 取代它的是那一档
  陈述; 同一版本里并列的不同取值分不出先后, 判为争议 (与事实层同键并列同一口径);
- 其他原文行 (只作为因果引用的结论或前提出现): 可见且未被淘汰即有效。

01 登记过断言的行 (条件化更新开关打开时才进入核对) 先看 01 的可见性: 被取代、被撤回、
落入例外窗口或与查询语境冲突的行不作现状; 其余照常按主体状态判定。信任状态按承载
这一行的切片读取, 与切片节点同一口径; 一批节点只做固定的几次查询。
"""

from __future__ import annotations

import sqlite3
from collections.abc import Mapping, Sequence

from dmsa.memory.coding.trust import STATE_DISPUTED, STATE_EVICTED
from dmsa.memory.coding.trust_store import states_map
from dmsa.memory.kernel.support_eval import MAX_REV, NOT_KNOWN, UNKNOWN, Intrinsic, SupportState
from dmsa.memory.kernel.support_nodes import ClaimRules, Node, slots
from dmsa.memory.kernel.support_progress_store import ACTION_WITHDRAW
from dmsa.memory.kernel.support_properties import current_properties
from dmsa.memory.kernel.support_property_grammar import Property, property_statement
from dmsa.memory.kernel.support_rules import (
    STATUS_REVOKED,
    latest_status,
    line_offsets,
    provision,
    status_statement,
)
from dmsa.memory.kernel.support_validity import in_window, validity_window


def carriers(
    db: sqlite3.Connection, scope: str, mids: Sequence[str]
) -> dict[str, list[tuple[str, int, int]]]:
    """返回每条消息里各切片在消息正文中的 (切片 ID, 起始, 结束), 用来定位某一行."""
    found: dict[str, list[tuple[str, int, int]]] = {}
    if not mids:
        return found
    for row in db.execute(
        "SELECT c.id,c.message_id,c.start,c.end FROM chunks c "
        f"WHERE c.user_id=? AND c.message_id IN ({slots(mids)}) ORDER BY c.start,c.id",
        (scope, *mids),
    ).fetchall():
        found.setdefault(str(row["message_id"]), []).append(
            (str(row["id"]), int(row["start"]), int(row["end"]))
        )
    return found


def _property(
    db: sqlite3.Connection,
    scope: str,
    node: Node,
    stated: Property,
    own_rev: int,
    day: str,
    limit: int,
) -> Intrinsic | None:
    """按同一 (主体, 属性) 的最新一档取值判定一行; 没有更新的陈述时返回 None.

    更新版本里的取值与本行不同即被取代; 与最新取值相同的复述仍是现状。本行就在最新
    一档里、而同一版本还有别的取值时, 分不出先后, 判为争议并把并列的陈述一并给出。
    """
    top = current_properties(db, scope, stated.subject, stated.relation, day, limit)
    if not top or top[0].revision < own_rev:
        return None
    if top[0].revision > own_rev:
        if stated.value in {row.value for row in top}:
            return None
        return Intrinsic(SupportState.WITHDRAWN, True, "superseded", tuple(row.node for row in top))
    rivals = tuple(row.node for row in top if row.value != stated.value)
    if rivals and node.id in {row.node for row in top}:
        return Intrinsic(SupportState.DISPUTED, True, "conflict", rivals)
    return None


def _by_status(
    db: sqlite3.Connection,
    scope: str,
    node: Node,
    item: str,
    own_rev: int,
    day: str,
    limit: int,
    claims: ClaimRules | None = None,
) -> Intrinsic:
    """按主体状态判定一行: 状态行看自己是否仍是最新, 条款行看主体是否已被取消.

    条款行若自己写明了有效期, 窗口已过 (或尚未开始) 就不再作现状, 原因码与事实的
    有效期同一口径; 主体已被取消时仍报「已取消」并指向那条状态行, 它比窗口更具体。
    """
    withdrawn, supported = SupportState.WITHDRAWN, SupportState.SUPPORTED
    status = status_statement(node.body)
    if status is not None:
        latest = latest_status(db, scope, status.subject, day, limit)
        if latest is not None and (latest.revision, latest.node) > (own_rev, item):
            return Intrinsic(withdrawn, True, "superseded", (latest.node,))
        return Intrinsic(supported, True, "status")
    subject = provision(node.body)
    if subject is not None:
        latest = latest_status(db, scope, subject, day, limit)
        if latest is not None and latest.action == STATUS_REVOKED:
            return Intrinsic(withdrawn, True, "revoked", (latest.node,))
    stated = property_statement(node.body)
    if stated is not None:
        judged = _property(db, scope, node, stated, own_rev, day, limit)
        if judged is not None:
            return judged
    window = validity_window(node.body)
    if window is not None and not in_window(window, day):
        return Intrinsic(withdrawn, True, "outside_validity")
    if claims is not None and claims.is_restricted(node.key, node.body):
        return Intrinsic(supported, True, "restricted")
    return Intrinsic(supported, True, "root")


def _line_spans(content: Mapping[str, str]) -> dict[str, dict[str, tuple[int, int]]]:
    """返回每条消息里各行文字第一次出现的 (起始, 结束) 区间."""
    found: dict[str, dict[str, tuple[int, int]]] = {}
    for mid, text in content.items():
        spans = found.setdefault(mid, {})
        for start, end, line in line_offsets(text):
            spans.setdefault(line, (start, end))
    return found


def _chunk_of(
    spans: Mapping[str, Mapping[str, tuple[int, int]]],
    carriers: Mapping[str, list[tuple[str, int, int]]],
    mid: str,
    body: str,
) -> str:
    """返回承载这一行的切片 ID; 正文里没有这一整行、或没有切片完整覆盖它时返回空串."""
    place = spans.get(mid, {}).get(body)
    if place is None:
        return ""
    return next(
        (
            chunk_id
            for chunk_id, start, end in carriers.get(mid, ())
            if start <= place[0] and place[1] <= end
        ),
        "",
    )


def line_intrinsics(
    db: sqlite3.Connection,
    nodes: Sequence[tuple[str, Node]],
    owner: str,
    day: str,
    rev: int,
    decisions: Mapping[str, str],
    claims: ClaimRules | None = None,
) -> dict[str, Intrinsic]:
    """计算原文行节点的自身判定; 调用方作用域内的行受 ``rev`` 约束."""
    pending, withdrawn = SupportState.PENDING, SupportState.WITHDRAWN
    found: dict[str, Intrinsic] = {}
    by_scope: dict[str, list[tuple[str, Node]]] = {}
    for item, node in nodes:
        by_scope.setdefault(node.scope, []).append((item, node))
    for scope, members in by_scope.items():
        limit = rev if scope == owner else MAX_REV
        mids = sorted({node.key for _, node in members})
        rows = db.execute(
            "SELECT m.id,m.content,r.revision FROM messages m "
            "JOIN requests r ON r.user_id=m.user_id AND r.request_id=m.request_id "
            f"WHERE m.user_id=? AND m.id IN ({slots(mids)})",
            (scope, *mids),
        ).fetchall()
        written = {str(row["id"]): int(row["revision"]) for row in rows}
        content = {str(row["id"]): str(row["content"]) for row in rows}
        carrying = carriers(db, scope, mids)
        chunk_ids = sorted({chunk_id for items in carrying.values() for chunk_id, _, _ in items})
        trust = states_map(db, scope, chunk_ids)
        spans = _line_spans(content)
        for item, node in members:
            if node.key not in written:
                found[item] = Intrinsic(withdrawn, False, UNKNOWN)
                continue
            own_rev = written[node.key]
            if own_rev > limit:
                found[item] = Intrinsic(withdrawn, False, NOT_KNOWN)
                continue
            if decisions.get(item) == ACTION_WITHDRAW:
                found[item] = Intrinsic(withdrawn, True, ACTION_WITHDRAW)
                continue
            carrier = _chunk_of(spans, carrying, node.key, node.body)
            if not carrier:
                # 正文里没有这一整行: 只是一行中间的片段, 不予采信。
                found[item] = Intrinsic(withdrawn, False, UNKNOWN)
            elif trust.get(carrier) == STATE_EVICTED:
                found[item] = Intrinsic(withdrawn, True, "evicted")
            elif trust.get(carrier) == STATE_DISPUTED:
                found[item] = Intrinsic(pending, True, "contradicted")
            elif (rule := claims.hidden_of(node.key, node.body) if claims else None) is not None:
                found[item] = Intrinsic(withdrawn, True, rule[0], rule[1])
            else:
                found[item] = _by_status(db, scope, node, item, own_rev, day, limit, claims)
    return found


__all__ = ["carriers", "line_intrinsics"]
