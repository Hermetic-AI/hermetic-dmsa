"""按版本读取当前可见断言与变更记录: 交给 05 的只读交接入口.

对应交接约定 ``scope_revision.visible_claims``: 输入 scope、有效日、已知
版本和可选实体筛选, 输出当前可见断言及其来源与限制; 每条断言可追到
claim_id、mid、原文区间、主体、关系、值、条件、有效区间和 known_rev.
另提供 :func:`revision_changes` 按版本区间取覆盖事件的只读方法.

时间与版本语义 (与共用约定一致): ``known_rev`` 是已知版本上限, ``valid_at``
是事实有效日, 有效日区间与原文字符区间均左闭右开; 跨版本不修改原句;
不可见 (被覆盖/撤回)、未知与已限制 (例外残余) 三者分开表达. 本模块只读,
不写任何状态; 覆盖事件由写入侧 (:mod:`dmsa.memory.coding.scope_store`)
在同一事务内追加.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from typing import Any

from dmsa.memory.coding.scope_store import ensure_scope_tables
from dmsa.memory.kernel.scope_guards import (
    Guard,
    guard_from_json,
    guard_matches_context,
    guard_subset,
    renamed_subjects,
)

__all__ = ["ClaimView", "revision_changes", "visible_claims"]


@dataclass(frozen=True)
class ClaimView:
    """一条当前可见断言及其来源、限制与生效覆盖档位."""

    claim_id: str
    mid: str
    request_id: str
    revision: int
    subject: str
    relation: str
    value: str
    guard: Guard
    valid_from: str
    valid_to: str
    modality: str
    span_start: int
    span_end: int
    body: str
    role: str
    restricted_by: tuple[str, ...] = field(default=())
    last_op: str = ""

    def to_dict(self) -> dict[str, Any]:
        """返回可序列化视图; guard 转成键值对列表."""
        return {
            "claim_id": self.claim_id,
            "mid": self.mid,
            "request_id": self.request_id,
            "revision": self.revision,
            "subject": self.subject,
            "relation": self.relation,
            "value": self.value,
            "guard": [list(pair) for pair in self.guard],
            "valid_from": self.valid_from,
            "valid_to": self.valid_to,
            "modality": self.modality,
            "span_start": self.span_start,
            "span_end": self.span_end,
            "body": self.body,
            "role": self.role,
            "restricted_by": list(self.restricted_by),
            "last_op": self.last_op,
        }


def visible_claims(
    db: sqlite3.Connection,
    scope: str,
    *,
    valid_at: str = "",
    known_rev: int | None = None,
    subject: str = "",
    relation: str = "",
    context: Guard = (),
) -> list[ClaimView]:
    """返回该 scope 在 (valid_at, known_rev) 坐标下当前可见的断言.

    ``context`` 是查询语境的 guard (如 (("day_class", "workday"),)): 与语境
    必然冲突的断言被排除, 语境未给出的维度不参与排除并保留条件标注;
    city→region 的语境消解只依据库内 belongs_to 声明.
    """
    ensure_scope_tables(db)
    rev_cap = known_rev if known_rev is not None else 1 << 62
    rows = db.execute(
        "SELECT * FROM scope_claims WHERE user_id=? AND revision<=? ORDER BY revision, rowid",
        (scope, rev_cap),
    ).fetchall()
    overrides = db.execute(
        "SELECT * FROM scope_overrides WHERE user_id=? AND revision<=? "
        "ORDER BY revision, event_seq",
        (scope, rev_cap),
    ).fetchall()
    by_id = {str(row["claim_id"]): row for row in rows}
    contains = _contains(db, scope, rev_cap)
    if valid_at and "month" not in dict(context):
        context += (("month", valid_at[5:7]),)
    hidden: dict[str, tuple[str, str]] = {}
    restricted: dict[str, list[str]] = {}
    last_op: dict[str, str] = {}
    for event in overrides:
        old_id = str(event["old_claim_id"])
        new_id = str(event["new_claim_id"])
        op = str(event["op"])
        new_row = by_id.get(new_id)
        old_row = by_id.get(old_id)
        if new_row is None or old_row is None or not _applies_at(new_row, valid_at):
            continue
        if op in ("REPLACE", "RETRACT"):
            if valid_at or not new_row["valid_from"]:
                hidden[old_id] = (op, new_id)
        elif op == "EXCEPT":
            new_guard = guard_from_json(new_row["guard"])
            old_guard = guard_from_json(old_row["guard"])
            dated = new_row["valid_from"] or new_row["valid_to"]
            # 未限定年份的周期例外一直约束一般规则，在非例外月份也保留说明。
            if dated and valid_at and not guard_matches_context(new_guard, context):
                continue
            inside = not new_guard or guard_subset(old_guard + context, new_guard, contains) is True
            if inside and (valid_at or not dated):
                hidden[old_id] = (op, new_id)
            else:
                restricted.setdefault(old_id, []).append(new_id)
                last_op[old_id] = op
    names = renamed_subjects(rows)
    subject = names.get(subject.casefold(), subject.casefold())
    seen = set()
    views: list[ClaimView] = []
    for row in rows:
        claim_id = str(row["claim_id"])
        if row["relation"] == "rename" and relation != "rename":
            continue
        if claim_id in hidden or row["modality"] == "retract":
            continue
        if str(row["relation"]) == "belongs_to" and relation != "belongs_to":
            # 包含声明是内部管道, 除非显式筛选, 不混入下游可见断言.
            continue
        claim_guard = guard_from_json(str(row["guard"]))
        if not _applies_at(row, valid_at):
            continue
        if subject and names.get(row["subject"], row["subject"]) != subject:
            continue
        if relation and str(row["relation"]) != relation:
            continue
        if context and not guard_matches_context(claim_guard, context):
            # 只排除同维度异值的可证冲突; 语境未给出的维度不参与排除,
            # 未证实包含关系的 city 语境保留候选并带条件标注, 供下游展示条件.
            continue
        notes = tuple(f"except_by:{new_id}" for new_id in restricted.get(claim_id, ()))
        key = (
            row["subject"],
            row["relation"],
            row["value"],
            row["guard"],
            row["valid_from"],
            row["valid_to"],
            row["role"],
            row["modality"],
        )
        if key in seen:
            continue
        seen.add(key)
        views.append(_view_of(row, claim_guard, notes, last_op.get(claim_id, "")))
    return views


def revision_changes(
    db: sqlite3.Connection,
    scope: str,
    *,
    since_revision: int = 0,
    until_revision: int | None = None,
) -> list[dict[str, Any]]:
    """按写入版本区间 (since, until] 返回覆盖事件及双方断言摘要, 只读."""
    ensure_scope_tables(db)
    rev_cap = until_revision if until_revision is not None else 1 << 62
    events = db.execute(
        "SELECT * FROM scope_overrides WHERE user_id=? AND revision>? AND revision<=? "
        "ORDER BY revision, event_seq",
        (scope, since_revision, rev_cap),
    ).fetchall()
    result: list[dict[str, Any]] = []
    for event in events:
        entry: dict[str, Any] = {
            "scope": scope,
            "event_id": str(event["event_id"]),
            "revision": int(event["revision"]),
            "event_seq": int(event["event_seq"]),
            "op": str(event["op"]),
            "reason": str(event["reason"]),
            "old": _claim_summary(db, scope, str(event["old_claim_id"])),
            "new": _claim_summary(db, scope, str(event["new_claim_id"])),
        }
        result.append(entry)
    return result


def _view_of(row: sqlite3.Row, guard: Guard, notes: tuple[str, ...], last_op: str) -> ClaimView:
    return ClaimView(
        claim_id=str(row["claim_id"]),
        mid=str(row["mid"]),
        request_id=str(row["request_id"]),
        revision=int(row["revision"]),
        subject=str(row["subject"]),
        relation=str(row["relation"]),
        value=str(row["value"]),
        guard=guard,
        valid_from=str(row["valid_from"]),
        valid_to=str(row["valid_to"]),
        modality=str(row["modality"]),
        span_start=int(row["span_start"]),
        span_end=int(row["span_end"]),
        body=str(row["body"]),
        role=str(row["role"]),
        restricted_by=notes,
        last_op=last_op,
    )


def _applies_at(row: sqlite3.Row, valid_at: str) -> bool:
    """有效日区间左闭右开; 空串端点表示无界."""
    if valid_at:
        if str(row["valid_from"]) and valid_at < str(row["valid_from"]):
            return False
        if str(row["valid_to"]) and valid_at >= str(row["valid_to"]):
            return False
    return True


def _contains(
    db: sqlite3.Connection, scope: str, rev_cap: int
) -> dict[tuple[str, str], tuple[tuple[str, str], ...]]:
    """读取 belongs_to 声明; 只消费显式声明, 不做地名推断."""
    rows = db.execute(
        "SELECT subject, value FROM scope_claims WHERE user_id=? AND relation='belongs_to' "
        "AND modality='assert' AND role='user' AND revision<=? ORDER BY revision",
        (scope, rev_cap),
    ).fetchall()
    contains: dict[tuple[str, str], list[tuple[str, str]]] = {}
    for row in rows:
        contains.setdefault(("city", str(row["subject"])), []).append(("region", str(row["value"])))
    return {key: tuple(values) for key, values in contains.items()}


def _claim_summary(db: sqlite3.Connection, scope: str, claim_id: str) -> dict[str, Any] | None:
    row = db.execute(
        "SELECT claim_id, mid, revision, subject, relation, value, guard, valid_from, "
        "valid_to, body, modality, request_id, span_start, span_end "
        "FROM scope_claims WHERE user_id=? AND claim_id=?",
        (scope, claim_id),
    ).fetchone()
    if row is None:
        return None
    summary = dict(row)
    summary["guard"] = [list(pair) for pair in guard_from_json(row["guard"])]
    return summary


def replay_sources(db: sqlite3.Connection, scope: str) -> list[dict[str, Any]]:
    """仅列出可追溯的原件与缺口，绝不从当前值倒推旧值或补造时间。"""
    rows = db.execute(
        "SELECT r.revision,r.request_id,m.id AS mid,m.ordinal,m.timestamp,m.content,m.role "
        "FROM requests r LEFT JOIN messages m ON m.user_id=r.user_id "
        "AND r.request_id=m.request_id WHERE r.user_id=? ORDER BY r.revision,m.ordinal",
        (scope,),
    )
    result = []
    for row in rows:
        status = "available"
        if not row["content"]:
            status = "missing_source"
        elif row["timestamp"] is None:
            status = "missing_time"
        result.append({**dict(row), "status": status})
    return result
