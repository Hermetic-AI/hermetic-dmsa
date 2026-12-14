"""派生条目的来源支持检查: 来源全部失效的派生规则不再进入检索.

合并与迁移把一组来源切片升格成一条派生条目。写入时已经剔除被淘汰与已争议的
来源（:meth:`ConsolidationService._usable`）, 但来源在派生条目写入**之后**才失效
时, 派生条目此前不受影响 —— 一条已失效的经验会借派生条目重新进入检索, 包括
迁移到别的仓库的那一份。本模块在检索排序阶段补上同一道检查:

- 一条派生条目的来源**全部**被淘汰或判为争议时, 与被淘汰的条目同样对待;
- 只要还有一条来源可用, 派生条目照常参与排序（规则正文仍被剩余来源支持）;
- 非派生条目不受影响。

来源与派生条目可能不在同一作用域（迁移的来源留在源仓库）, 因此按来源所在的
作用域读取状态。状态取的是当前值, 与淘汰标记本身一样不随时序坐标回放。
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterable

from dmsa.memory.coding.trust import STATE_DISPUTED, STATE_EVICTED
from dmsa.memory.coding.trust_store import states_map

UNUSABLE_STATES = (STATE_EVICTED, STATE_DISPUTED)


def _source_ids(value: object) -> tuple[str, ...]:
    """把来源列表的 JSON 列还原成字符串元组; 解析失败按没有来源处理."""
    try:
        parsed = json.loads(str(value or "[]"))
    except (TypeError, ValueError):
        return ()
    return tuple(str(item) for item in parsed) if isinstance(parsed, list) else ()


def _tracked_sources(
    db: sqlite3.Connection, user_id: str, ids: tuple[str, ...]
) -> dict[str, list[tuple[str, str]]]:
    """返回候选里派生条目的来源清单: 条目 ID → [(来源作用域, 来源切片 ID), ...]."""
    slots = ",".join("?" for _ in ids)
    tracked: dict[str, list[tuple[str, str]]] = {}
    consolidations = db.execute(
        "SELECT chunk_id, source_ids FROM memory_consolidations "
        f"WHERE user_id=? AND chunk_id IN ({slots})",
        (user_id, *ids),
    ).fetchall()
    for row in consolidations:
        key = str(row["chunk_id"])
        tracked.setdefault(key, []).extend(
            (user_id, item) for item in _source_ids(row["source_ids"])
        )
    transfers = db.execute(
        "SELECT chunk_id, source_scope, source_ids FROM memory_transfers "
        f"WHERE user_id=? AND chunk_id IN ({slots})",
        (user_id, *ids),
    ).fetchall()
    for row in transfers:
        key = str(row["chunk_id"])
        scope = str(row["source_scope"])
        tracked.setdefault(key, []).extend(
            (scope, item) for item in _source_ids(row["source_ids"])
        )
    return tracked


def unsupported_derived(
    db: sqlite3.Connection, user_id: str, chunk_ids: Iterable[str]
) -> set[str]:
    """返回候选中来源全部不可用（淘汰或争议）的派生条目 ID.

    只读查询; 非派生条目与没有来源记录的条目不在返回值里。
    """
    ids = tuple(dict.fromkeys(chunk_ids))
    if not ids:
        return set()
    tracked = _tracked_sources(db, user_id, ids)
    states: dict[tuple[str, str], str] = {}
    by_scope: dict[str, list[str]] = {}
    for pairs in tracked.values():
        for scope, source in pairs:
            by_scope.setdefault(scope, []).append(source)
    for scope, sources in by_scope.items():
        found = states_map(db, scope, tuple(sources))
        states.update(((scope, source), state) for source, state in found.items())
    return {
        key
        for key, pairs in tracked.items()
        if pairs and all(states.get(pair) in UNUSABLE_STATES for pair in pairs)
    }
