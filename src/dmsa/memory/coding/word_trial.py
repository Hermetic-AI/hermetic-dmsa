"""完整词检索对照。只在隔离开发库扫描授权分区，不修改原文和向量。"""

import math
import re
import sqlite3
from functools import lru_cache
from typing import Any

from dmsa.errors import ConfigError
from dmsa.memory.coding.temporal import AsOf, as_of_filter


@lru_cache(maxsize=1)
def _segmenter() -> Any:
    try:
        import jieba  # type: ignore[import-untyped]
    except ImportError as exc:
        raise ConfigError("完整词实验需要 jieba") from exc
    tokenizer = jieba.Tokenizer()
    for word in (
        "过道位",
        "登机口",
        "发票抬头",
        "报错码",
        "订单编号",
        "版本号",
        "失效时间",
        "无糖豆浆",
    ):
        tokenizer.add_word(word)
    return tokenizer


def words(query: str) -> tuple[str, ...]:
    """提取完整的中文搜索词，限制额外通道的计算量。"""
    terms = dict.fromkeys(
        word
        for word in _segmenter().cut_for_search(query, HMM=False)
        if re.fullmatch("[㐀-䶿一-鿿]{2,}", word) or word in {"不", "仅"}
    )
    return tuple(terms)[:32]


def word_ids(
    db: sqlite3.Connection, scope: str, query: str, limit: int, at: AsOf | None
) -> tuple[str, ...]:
    """同一可见分区计算词频，按逆文档频率加权，低信息词降权。"""
    terms = words(query)
    if not terms:
        return ()
    clause, params = as_of_filter("c", at)
    hits: dict[str, list[str]] = {term: [] for term in terms}
    count = 0
    for cid, text in db.execute(
        "SELECT c.id,c.text FROM chunks c WHERE c.user_id=?" + clause, (scope, *params)
    ):
        count += 1
        for term in terms:
            if term in text:
                hits[term].append(cid)
    scores: dict[str, float] = {}
    for term, ids in hits.items():
        weight = math.log1p((count - len(ids) + 0.5) / (len(ids) + 0.5))
        if term in {"我的", "的是", "什么", "多少", "请问", "可以", "知道", "一下"}:
            weight *= 0.1
        for cid in ids:
            scores[cid] = scores.get(cid, 0.0) + weight
    return tuple(sorted(scores, key=lambda cid: (-scores[cid], cid))[:limit])
