"""累加器自检: 一次主键读取的查询接口, 以及与独立全量重算的逐节点比对.

读取路径的重放不依赖累加器, 所以累加器出错不会污染检索结果; 这里的比对用来在
运维和测试中证明「增量传播 = 全量重算」, 不一致时强制同步一次即可整体重建。
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import date
from typing import Any

from dmsa.memory.kernel.support_eval import SupportState
from dmsa.memory.kernel.support_progress_store import current_states
from dmsa.memory.kernel.support_rebuild import rebuild_support
from dmsa.memory.kernel.support_store import scope_revision


@dataclass(frozen=True)
class IndexedSupport:
    """累加器里一个节点的当前结果 (一次主键读取, 不做任何重算)."""

    node: str
    state: SupportState
    groups: tuple[str, ...]
    computed_rev: int


def indexed_support(db: sqlite3.Connection, scope: str, node: str) -> IndexedSupport | None:
    """读取累加器里一个节点的当前结果; 没有记录时返回 None."""
    record = current_states(db, scope, [node]).get(node)
    if record is None:
        return None
    return IndexedSupport(node, SupportState(record.state), record.groups, record.computed_rev)


def verify_index(
    db: sqlite3.Connection,
    scope: str,
    *,
    revision: int | None = None,
    day: str | None = None,
) -> dict[str, Any]:
    """比对累加器与独立全量重算, 返回不一致的节点清单 (清单为空即一致)."""
    db.execute("SAVEPOINT verify_support")
    try:
        rev = scope_revision(db, scope) if revision is None else revision
        effective = day if day is not None else date.today().isoformat()
        expected = rebuild_support(db, scope, revision=rev, day=effective)
        stored = {
            str(row[0]): row
            for row in db.execute(
                "SELECT node,state,groups,computed_rev FROM support_current WHERE user_id=?",
                (scope,),
            )
        }
        progress = db.execute(
            "SELECT synced_rev,synced_day FROM support_progress WHERE user_id=?", (scope,)
        ).fetchone()
        stamps = {}
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='support_stamps'").fetchone():
            stamps = dict(
                db.execute("SELECT node,revision FROM support_stamps WHERE user_id=?", (scope,))
            )
    finally:
        db.execute("RELEASE verify_support")
    common = sorted(expected.keys() & stored.keys())
    wrong_state = [node for node in common if stored[node][1] != expected[node][0].value]
    wrong_groups = []
    for node in common:
        try:
            groups = json.loads(stored[node][2] or "[]")
        except (TypeError, ValueError):
            groups = None
        if groups != list(expected[node][1]):
            wrong_groups.append(node)
    # computed_rev 是该节点最后一次实际写入，未受影响的节点可早于全局水位。
    wrong_version = [
        node
        for node in common
        if stored[node][3] != stamps.get(node)
        or type(stored[node][3]) is not int
        or not 0 <= stored[node][3] <= rev
    ]
    stale = tuple(progress) != (rev, effective) if progress else bool(expected)
    mismatched = sorted(set(wrong_state + wrong_groups + wrong_version))
    missing = sorted(expected.keys() - stored.keys())
    extra = sorted(stored.keys() - expected.keys())
    return {
        "nodes": len(expected),
        "mismatched": mismatched,
        "missing": missing,
        "extra": extra,
        "wrong_state": wrong_state,
        "wrong_groups": wrong_groups,
        "wrong_version": wrong_version,
        "stale_snapshot": stale,
        "consistent": not (mismatched or missing or extra or stale),
    }


__all__ = ["IndexedSupport", "indexed_support", "verify_index"]
