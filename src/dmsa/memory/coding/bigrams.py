"""按分区和修订号惰性构建的双字倒排。每个库只保留最近一个分区。"""

from __future__ import annotations

import re
from collections import Counter
from typing import TYPE_CHECKING

from dmsa.memory.coding import pair_store
from dmsa.memory.coding.tokenize import _CJK_RANGES
from dmsa.memory.coding.trials import active_trial

if TYPE_CHECKING:
    from dmsa.memory.coding.storage import CodingStore
    from dmsa.memory.coding.temporal import AsOf

_PAIR = re.compile(f"(?=([{_CJK_RANGES}]{{2}}))")


def recall_pairs(
    store: CodingStore,
    scope: str,
    query: str,
    existing: tuple[str, ...],
    limit: int,
    as_of: AsOf | None,
) -> tuple[str, ...]:
    """双字独立预算，优先低频词；历史查询先判可见再截断。"""
    keys = dict.fromkeys(p for p in _PAIR.findall(query) if p not in existing)
    if not keys:
        return ()
    revision = store.revision(scope)
    cache = store.pair_index
    indexed = pair_store.postings(store.db, scope, keys) if active_trial.get().incremental else None
    postings: dict[str, list[str]]
    if indexed is not None:
        postings = indexed
    elif cache is None or cache[:2] != (scope, revision):
        postings = {}
        for cid, text in store.db.execute(
            "SELECT id,text FROM chunks WHERE user_id=? ORDER BY id", (scope,)
        ):
            for pair in set(_PAIR.findall(text)):
                postings.setdefault(pair, []).append(cid)
        store.pair_index = (scope, revision, postings)
    else:
        postings = cache[2]
    terms = sorted((p for p in keys if p in postings), key=lambda p: len(postings[p]))[:12]
    counts: Counter[str] = Counter()
    for term in terms:
        counts.update(postings[term])
    ordered = [cid for cid, _ in counts.most_common()]
    if as_of is None:
        return tuple(ordered[:limit])
    result: list[str] = []
    for start in range(0, len(ordered), 400):
        part = ordered[start : start + 400]
        visible = {r["id"] for r in store.rows_by_ids(scope, tuple(part), as_of)}
        result.extend(cid for cid in part if cid in visible)
        if len(result) >= limit:
            break
    return tuple(result[:limit])
