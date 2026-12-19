"""将同一分区已核准的 AdaptiveSchema 证据绑定到修订请求。"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import replace

from dmsa.memory.coding.adaptive_registry import Registry as Adaptive
from dmsa.memory.coding.models import CodingMemoryConflictError as Conflict
from dmsa.memory.coding.models import CodingMemoryValidationError as Invalid
from dmsa.memory.conditional.ranges import Registry
from dmsa.memory.conditional.types import Change, DomainField, Where


def read_adaptive(db: sqlite3.Connection, partition: tuple[str, str]) -> Adaptive:
    """在当前事务快照内重建字段定义和候选归属。"""
    state = Adaptive()
    if db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='adaptive_events'"
    ).fetchone():
        for row in db.execute(
            "SELECT version,payload FROM adaptive_events WHERE user_id=? AND domain=? "
            "ORDER BY version",
            partition,
        ):
            state.apply(row[0], json.loads(row[1]))
    return state


def definitions(state: Adaptive, *, history: bool = False) -> Registry:
    """保留稳定编号，停用的定义仅可解释历史事实。"""
    return {
        "@" + key: DomainField("@" + key, r["kind"], r["meaning"], r["role"], r["unit"])
        for key, r in state.fields.items()
        if history or key not in state.retired
    }


def bind_source(state: Adaptive, c: Change) -> Change:
    """只从原请求同一主体的所有明示等值限制生成条件，未知和未审核均拒绝。"""
    terms: Where = {}
    origin = None
    for cid, row in state.rows.items():
        if row["request"] != c.source or row["subject"] != c.subject:
            continue
        current = (row["message"], row["role"])
        if origin is not None and origin != current:
            raise Invalid("mixed evidence roles or source messages")
        origin = current
        fid = state.bindings.get(cid)
        if fid is None:
            raise Invalid("unapproved adaptive candidate")
        state.active(fid)
        name = "@" + fid
        if row["state"] != "bound" or row["op"] != "eq" or name in terms:
            raise Invalid("expected one approved equality per adaptive field")
        terms[name] = row["value"]
    if origin is None:
        raise Invalid("no matching adaptive evidence")
    if any(k.startswith("@") and k not in terms for k in c.where):
        raise Invalid("unbound adaptive condition")
    if any(name in c.where and c.where[name] != v for name, v in terms.items()):
        raise Conflict("adaptive field value changed")
    return replace(c, where={**c.where, **terms}, schema_version=state.version)
