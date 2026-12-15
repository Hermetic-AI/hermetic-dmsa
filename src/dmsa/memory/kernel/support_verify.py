"""累加器自检: 一次主键读取的查询接口, 以及与独立全量重算的逐节点比对.

读取路径的重放不依赖累加器, 所以累加器出错不会污染检索结果; 这里的比对用来在
运维和测试中证明「增量传播 = 全量重算」, 不一致时强制同步一次即可整体重建。
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from typing import Any

from dmsa.memory.kernel.support_eval import SupportState
from dmsa.memory.kernel.support_progress_store import current_states
from dmsa.memory.kernel.support_rebuild import rebuild_support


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
    expected = rebuild_support(db, scope, revision=revision, day=day)
    stored = current_states(db, scope, sorted(expected))
    mismatched = sorted(
        node
        for node, (state, complete) in expected.items()
        if node in stored and (stored[node].state, stored[node].groups) != (state.value, complete)
    )
    missing = sorted(node for node in expected if node not in stored)
    extra = sorted(node for node in stored if node not in expected)
    return {
        "nodes": len(expected),
        "mismatched": mismatched,
        "missing": missing,
        "extra": extra,
        "consistent": not mismatched and not missing and not extra,
    }


__all__ = ["IndexedSupport", "indexed_support", "verify_index"]
