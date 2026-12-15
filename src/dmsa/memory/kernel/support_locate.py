"""接入方向 04 的原始证据定位: 长切片按查询定位目标句与必要限定.

``SearchPolicy.source_span`` 打开时使用。04 负责定位、消歧与整句预算装配
(:func:`locate_span`); 本模块只做接线: 对装包前的每条证据, 片长超过单片预算时, 以与
查询最相关的一句为锚点调用 :func:`locate_span`, 在同一预算内得到「目标句 + 小节标题 /
生效日期 / 适用主体 / 否定例外」。定位完整 (``ok``) 时把交付收窄到这一区间 —— 来源头的
``chars`` 同步改写, 正文仍逐字等于原文; 不完整、歧义或放不下时不改写, 交给原有装包。
只认 ``ok`` 是保守选择: 残缺的限定宁可按原样交付整片, 也不冒「截掉否定语」的风险。
"""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Mapping
from typing import Any

from dmsa.memory.kernel.source_span import digest_text, locate_span
from dmsa.memory.kernel.span_segments import Segment, segment_text
from dmsa.memory.kernel.span_types import SpanAnchor
from dmsa.memory.kernel.support_nodes import slots
from dmsa.observability import observe_count

# 单片证据的定位预算: 片长超过它的证据才定位 (默认切片上限 1800 字符)。
SPAN_CHARS = 600
_ASCII_WORD = re.compile(r"[a-z][a-z'-]+")
_CJK_RUN = re.compile(r"[\u4e00-\u9fff]+")


def _terms(query: str) -> frozenset[str]:
    """查询的匹配词: 英文单词与中文二元片段 (小写)."""
    lowered = query.casefold()
    terms = set(_ASCII_WORD.findall(lowered))
    for run in _CJK_RUN.findall(lowered):
        terms.update(run[index : index + 2] for index in range(len(run) - 1))
    return frozenset(terms)


def _scored(segment: Segment, terms: frozenset[str]) -> tuple[int, int]:
    """一句的匹配得分与位置: 命中的查询词数, 以及负的结束偏移 (同分取靠前的一句)."""
    text = segment.text.casefold()
    return (sum(term in text for term in terms), -segment.end)


def _anchor(text: str, query: str) -> str:
    """选出与查询最相关的一句作为定位锚点; 只有一句、或没有一句沾到查询词时返回空串."""
    segments = segment_text(text)
    terms = _terms(query)
    if len(segments) <= 1 or not terms:
        return ""
    score, best = max(
        ((_scored(segment, terms), segment) for segment in segments),
        key=lambda pair: pair[0],
    )
    return best.text if score[0] > 0 else ""


def _revisions(db: sqlite3.Connection, scope: str, ids: list[str]) -> dict[str, int]:
    """返回这些切片的写入版本."""
    rows = db.execute(
        "SELECT c.id,r.revision FROM chunks c JOIN requests r ON r.user_id=c.user_id "
        f"AND r.request_id=c.request_id WHERE c.user_id=? AND c.id IN ({slots(ids)})",
        (scope, *ids),
    ).fetchall()
    return {str(row["id"]): int(row["revision"]) for row in rows}


def locate_rewrites(
    db: sqlite3.Connection,
    scope: str,
    rows: Mapping[str, Mapping[str, Any]],
    query: str,
    *,
    known_rev: int | None,
    skip: frozenset[str] = frozenset(),
) -> dict[str, tuple[int, int, str]]:
    """返回需要按定位收窄的证据 (相对各片正文的 起始, 结束, 新正文).

    ``rows`` 是装包用的行 (ID → 行); ``skip`` 是已经被有效性闸门收窄过的证据, 不再定位。
    """
    long = {
        cid: row
        for cid, row in rows.items()
        if cid not in skip and len(str(row["text"])) > SPAN_CHARS
    }
    if not long or not query.strip():
        return {}
    revisions = _revisions(db, scope, sorted(long))
    found: dict[str, tuple[int, int, str]] = {}
    for cid, row in sorted(long.items()):
        text = str(row["text"])
        anchor = _anchor(text, query)
        if not anchor:
            continue
        location = locate_span(
            text,
            source_id=cid,
            revision=revisions.get(cid, 0),
            digest=digest_text(text),
            anchor=SpanAnchor(quote=anchor),
            known_rev=known_rev,
            max_chars=SPAN_CHARS,
        )
        if location.reason == "ok" and len(location.excerpt) < len(text):
            found[cid] = (location.start, location.end, location.excerpt)
    observe_count("dmsa.span.located", len(found))
    observe_count("dmsa.span.examined", len(long))
    return found


__all__ = ["SPAN_CHARS", "locate_rewrites"]
