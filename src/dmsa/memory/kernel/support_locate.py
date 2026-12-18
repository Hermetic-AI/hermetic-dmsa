"""04 读取接线。只缩短能独立验证的原件，绝不自行扩读闸门外的切片。"""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Mapping
from functools import lru_cache
from typing import Any

from dmsa.memory.coding.ids import chunk_id, message_id
from dmsa.memory.coding.models import CodingMemoryValidationError, SourceMessage
from dmsa.memory.kernel.span_boundaries import comparable, conflicts, fields, independent_rate
from dmsa.memory.kernel.span_expand import prose_location
from dmsa.memory.kernel.span_segments import HEADING, Segment, qualifier_flags, segment_text
from dmsa.memory.kernel.span_types import SpanAnchor, SpanLocation, refuse
from dmsa.memory.kernel.support_nodes import slots
from dmsa.observability import observe_count

SPAN_CHARS = 600
_ASCII_WORD = re.compile(r"[a-z][a-z'-]+")
# 冠词等虚词不能让相邻句凭借限定语中的主题反超正文，也不能用于打破真实平局。
_FUNCTION_WORDS = frozenset({"an", "the", "of", "for", "is", "are", "was", "were", "be"})
_CJK_RUN = re.compile(r"[\u4e00-\u9fff]+")


def _terms(query: str) -> set[str]:
    """提取英文词、中文二元片段与单字主体。"""
    words = set(_ASCII_WORD.findall(query)) - _FUNCTION_WORDS
    for run in _CJK_RUN.findall(query):
        if len(run) == 1 and run not in "年月日元的为是多少":
            words.add(run)
        words.update(run[i : i + 2] for i in range(len(run) - 1))
    return words


def _select(segments: tuple[Segment, ...], query: str) -> tuple[Segment, ...]:
    """日期、金额、单位与否定先作约束；标题和近邻条件补充语境，同分拒绝猜测。"""
    normalized = comparable(query)
    required, words = fields(normalized), _terms(normalized)
    if not required and not words:
        return ()

    # 缓存只活在一次定位内，不跨用户、版本或查询保留文本。
    @lru_cache(maxsize=128)
    def analyze(raw: str) -> tuple[str, set[str], bool, bool]:
        line = comparable(raw)
        flags = qualifier_flags(raw)
        attaches = any(flags) and not independent_rate(line)
        return line, fields(line), attaches, attaches and flags[0]

    best = (0, 0, 0)
    winners: list[Segment] = []
    seen: set[str] = set()
    best_words: set[str] = set()
    heading = condition = ""
    for index, seg in enumerate(segments):
        line, local, attaches, _ = analyze(seg.text)
        if seg.kind == HEADING:
            heading, condition = line, ""
            continue
        context = heading + " " + condition if heading or condition else ""
        if index + 1 < len(segments):
            after = segments[index + 1]
            if after.section == seg.section and analyze(after.text)[3]:
                context += " " + analyze(after.text)[0]
        # 条件只属于紧邻的正文，不能隔着另一条独立价目借用年份。
        condition = line if attaches else ""
        common = {word for word in words if word in line or word in context}
        seen.update(common)
        if not required <= local:
            if not context or not required <= local | fields(context):
                continue
            if conflicts(required, local):
                continue
        matches = sum(word in line for word in words)
        direct = len(local & required)
        if not matches and not direct:
            continue
        score = len(common), matches, direct
        if score > best:
            winners, best, best_words = [seg], score, common
        elif score == best:
            winners.append(seg)
    # 不能把甲地命中的年份和乙地命中的主体拼成一个答案。
    if len(winners) == 1 and seen - best_words:
        return ()
    return tuple(winners)


def _anchor(text: str, query: str) -> str:
    """调试入口。正文重复时实际定位用位置而非再次找首个字面命中。"""
    segments = segment_text(text)
    winners = _select(segments, query) if len(segments) > 1 else ()
    return winners[0].text if len(winners) == 1 else ""


def _locate_verified(
    text: str, query: str, source_id: str, revision: int, limit: int
) -> SpanLocation:
    """只接收通过独立校验的原件。相同引文由选中的原文字符区间消歧。"""
    segments = segment_text(text)
    winners = _select(segments, query)
    if len(winners) != 1:
        return refuse(source_id, revision, "ambiguous" if winners else "anchor_missing")
    seg = winners[0]
    return prose_location(
        text,
        segments,
        ((seg.start, seg.end),),
        SpanAnchor(quote=seg.text),
        (limit, len),
        source_id=source_id,
        revision=revision,
        compact=True,
    )


def _verified(
    db: sqlite3.Connection,
    scope: str,
    rows: Mapping[str, Mapping[str, Any]],
    known_rev: int | None,
) -> dict[str, tuple[str, int]]:
    """只核验整条纯文本消息。摘要、稳定 ID 与首次写版本来自 Add 的不同记录。

    requests.payload_hash 覆盖 session 和有序消息，不能用它验证缺少其他消息
    的请求。此处不调取未授权的兄弟消息或片外原文。多片交给 05 的 span_choices。
    """
    from dmsa.memory.coding.storage import CodingStore

    # 兼容只有 text 的内部请求级输入，仍按 scope、首消息和内容逐项验证。
    if not rows:
        return {}
    lookup = {key: key for key in rows}
    for key, row in rows.items():
        if set(row) == {"text"}:
            lookup.setdefault(chunk_id(message_id(scope, key, 0), 0, len(row["text"])), key)
    ids = sorted(lookup)
    records = db.execute(
        "SELECT c.id,c.message_id,c.request_id,c.session_id,c.role,c.end,"
        "m.timestamp,m.content,r.payload_hash,r.revision "
        "FROM chunks c JOIN requests r USING(user_id,request_id,session_id) "
        "JOIN messages m ON m.id=c.message_id AND m.user_id=c.user_id "
        "AND m.request_id=c.request_id AND m.session_id=c.session_id AND m.role=c.role "
        "JOIN memory_stats s ON s.user_id=c.user_id AND s.chunk_id=c.id "
        "WHERE c.user_id=? AND c.start=0 AND m.ordinal=0 AND c.text=m.content "
        "AND s.first_revision=r.revision AND r.revision>0 AND s.evicted=0 "
        f"AND c.id IN ({slots(ids)})",
        (scope, *ids),
    )
    verified = {}
    for record in records:
        cid, mid, request, session, role, end, timestamp, content, digest, revision = record
        key = lookup[cid]
        if (
            not digest
            or type(revision) is not int
            or not isinstance(content, str)
            or (known_rev is not None and revision > known_rev)
        ):
            continue
        row = rows[key]
        if (
            mid != message_id(scope, request, 0)
            or end != len(content)
            or cid != chunk_id(mid, 0, end)
        ):
            continue
        expected = {
            "id": cid,
            "user_id": scope,
            "message_id": mid,
            "request_id": request,
            "session_id": session,
            "role": role,
            "start": 0,
            "end": end,
            "text": content,
            "revision": revision,
        }
        if any(row.get(name, value) != value for name, value in expected.items()):
            continue
        try:
            original = SourceMessage(role, content, timestamp)
        except CodingMemoryValidationError:
            continue
        if CodingStore.payload_hash(session, (original,)) == digest:
            verified[key] = mid, revision
    return verified


def locate_rewrites(
    db: sqlite3.Connection,
    scope: str,
    rows: Mapping[str, Mapping[str, Any]],
    query: str,
    *,
    known_rev: int | None,
    skip: frozenset[str] = frozenset(),
) -> dict[str, tuple[int, int, str]]:
    """返回相对原片的完整收窄区间；不覆盖闸门改写，不将失败当作完整证据。"""
    long = {
        cid: row
        for cid, row in rows.items()
        if cid not in skip and len(str(row["text"])) > SPAN_CHARS
    }
    if not long or not query.strip():
        return {}
    found: dict[str, tuple[int, int, str]] = {}
    for cid, (mid, revision) in _verified(db, scope, long, known_rev).items():
        text = str(long[cid]["text"])
        location = _locate_verified(text, query, mid, revision, SPAN_CHARS)
        if location.complete and len(location.excerpt) < len(text):
            found[cid] = (location.start, location.end, location.excerpt)
    observe_count("dmsa.span.located", len(found))
    observe_count("dmsa.span.examined", len(long))
    return found


__all__ = ["SPAN_CHARS", "locate_rewrites"]
