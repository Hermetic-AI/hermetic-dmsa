"""浏览全量标准化样本。列表仅返回摘要，按原始位置读取单题。"""

from __future__ import annotations

import json
from itertools import islice
from typing import Any

from dmsa.console.comparison import datasets
from dmsa.console.comparison.store import Json, Store, one
from dmsa.console.settings import ConsoleSettings
from dmsa.errors import ConsoleError


def _matches(value: Any, term: str) -> bool:
    """只匹配内容，不把字典键名算作命中。"""
    if isinstance(value, dict):
        return any(_matches(v, term) for v in value.values())
    if isinstance(value, list):
        return any(_matches(v, term) for v in value)
    return term in str(value).casefold()


def _summary(row: Json, position: int) -> Json:
    """搜索和翻页都保留原始位置。"""
    return {
        "position": position,
        "case_id": row["case_id"],
        "category": row["category"],
        "query": row["query"],
        "ground_truth": row["ground_truth"],
    }


def page(
    store: Store, settings: ConsoleSettings, key: str, offset: int, limit: int, q: str
) -> Json:
    """副本直接按位置取页，路径引用和全文查询流式计数，只保留当前页。"""
    term = q.strip().casefold()
    if not term:
        with store.open() as db:
            ds = datasets.describe(db, settings, key)
            if ds["storage"] == "import":
                rows = db.execute(
                    "SELECT position,body FROM samples WHERE split_id=? AND position>=? "
                    "ORDER BY position LIMIT ?",
                    (ds["import_split_id"], offset, limit),
                )
                total = ds["total_cases"]
                return {
                    "total": total,
                    "matched": total,
                    "items": [_summary(json.loads(body), pos) for pos, body in rows],
                }

    items = []
    total = matched = 0
    for pos, row in enumerate(datasets.source(store, settings, key)):
        total += 1
        if term and not any(_matches(row[field], term) for field in datasets.FIELDS):
            continue
        if offset <= matched < offset + limit:
            items.append(_summary(row, pos))
        matched += 1
    return {"total": total, "matched": matched, "items": items}


def detail(store: Store, settings: ConsoleSettings, key: str, position: int) -> Json:
    """按原始位置返回完整样本，路径引用仍经过目录检查。"""
    with store.open() as db:
        ds = datasets.describe(db, settings, key)
        if ds["storage"] == "import":
            sample = one(
                db,
                "SELECT body FROM samples WHERE split_id=? AND position=?",
                ds["import_split_id"],
                position,
            )
            saved: Json = json.loads(sample[0])
            return saved
    row = next(islice(datasets.source(store, settings, key), position, None), None)
    if row is None:
        raise ConsoleError("找不到这条样本，请刷新列表。")
    return row
