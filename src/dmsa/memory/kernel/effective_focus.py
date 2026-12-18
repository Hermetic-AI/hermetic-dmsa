"""只在业务和日期都能核对时选择原始条款。调用方负责授权、范围、版本和装包。"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from operator import ge, gt, le, lt

from dmsa.memory.kernel.effective_focus_dates import (
    Stamp,
    dates,
    folded,
    has_date,
    interval,
    is_label,
    relation,
)
from dmsa.memory.kernel.effective_focus_notice import notice_subject, temporal_clause
from dmsa.memory.kernel.effective_focus_ranges import expanded, shared_year
from dmsa.memory.kernel.effective_focus_scope import compatible, duty_terms

_STOP_WORDS = (
    "the for and are was will would should must has have had do does what where which how when "
    "give only please show that this can who with from before after starting since effective "
    "onward onwards beginning prior or than through until later earlier policy rule rules "
    "apply applies applicable use used using valid current date inclusive specified requested "
    "day first last final validity quote record include its may authorizes authorises "
    "authorization authorised authorized"
)
_IGNORE = frozenset(_STOP_WORDS.split())
_COMPARE = {"ge": ge, "gt": gt, "le": le, "lt": lt}
_GENERIC_WORDS = (
    "提交 办理 使用 方式 要求 需要 提供 采用 申请 价格 费用 限额 上限 金额 条件 "
    "only submitted method amount price fee cost rate limit require received required made"
)
_GENERIC = frozenset(_GENERIC_WORDS.split())
_ZH_IGNORE = re.compile(
    r"获(?:得)?|被|授权|委托|接替|接任|只取|只给|只查|仅取|仅给|查询|请问|什么|如何|多少|适用|有效|生效|执行|应当|请给|请查|"
    r"之前|之后|以前|以后|当日|当天|开始|规定|按照|条款|政策|规则|标准|正式|的|[或和、，。；：]"
)
_UNCERTAIN = re.compile(
    r"未授权|未获授权|无权|不得授权|草案|拟于|尚未生效|未批准|已作废|已撤销|仅供讨论|征求意见|"
    r"\b(?:draft|proposed|tentative|revoked|cancelled|superseded|not authori[sz]ed)\b"
)
_WORD = re.compile(r"[a-z][a-z0-9-]+|[\u3400-\u9fff]+")
_TERM_ALIASES = {
    "tasting": "sample",
    "tastings": "sample",
    "sampling": "sample",
    "end": "valid",
    "ending": "valid",
    "one-spoon": "spoon",
}


@dataclass(frozen=True)
class _Rule:
    key: str
    bounds: tuple[tuple[str, Stamp], ...]
    overlap: frozenset[str]
    subject: frozenset[str]
    site: str
    notice_only: bool


def _terms(text: str, stamps: list[Stamp]) -> frozenset[str]:
    for stamp in reversed(stamps):
        text = text[: stamp.start] + " " + text[stamp.end :]
    tokens = set()
    for word in _WORD.findall(_ZH_IGNORE.sub(" ", text)):
        if word.isascii():
            if len(word) > 2 and word not in _IGNORE:
                token = word.removesuffix("s") if len(word) > 4 else word
                tokens.add(token)
                if alias := _TERM_ALIASES.get(token):
                    tokens.add(alias)
        else:
            tokens.update(word[i : i + 2] for i in range(len(word) - 1))
    return frozenset(tokens)


# 介词还可引入时间与状态，不能把冠词或状态词当地点。
_PLACE = re.compile(
    r"\b(?:in|at)\s+(?!(?:the|force|effect|use|close|end|start|midnight)\b)([a-z]{3,})\b"
)
_SITE = re.compile(
    r"\bat (?!the |midnight\b|close\b|end\b|start\b)([a-z-]+(?: [a-z-]+){0,3}?)"
    r"(?=[.,;:?!()]|$| (?:on|at|is|are|from|in|that|for|and|with|valid|effective|"
    r"through|until|starts?|ends?)\b)"
)
_ITEM = re.compile(
    r"([\u3400-\u9fff]{2,20})的([\u3400-\u9fff]{1,10}?(?:费|租金|价格|押金|票价|单价|额度|售价))"
)


def _site(text: str) -> str:
    """核对完整地点或费用所属方，不能只比较地点的首词。"""
    if match := _SITE.search(text):
        return match[1]
    if item := _ITEM.search(text):
        return item[1]
    return ""


def _same_item(request: str, text: str) -> bool:
    """两端都有明确费用归属时，费用和所属方都要对齐。"""
    if (ask := _ITEM.search(request)) and (row := _ITEM.search(text)):
        return ask[2] == row[2] and (ask[1].endswith(row[1]) or row[1].endswith(ask[1]))
    if (location := _SITE.search(request)) and (source := _SITE.search(text)):
        return location[1] == source[1]
    return True


_CLAUSE = re.compile(r"[。;!?]|\.\s+(?=[a-z])")


def _relevant(
    request: str, text: str, dates_in_row: list[Stamp], overlap: frozenset[str]
) -> bool | None:
    """返回正文相关性。仅发布方与通知意图相符时为 None，留待检查唯一性。"""
    if not overlap - _GENERIC:
        return False
    if len(overlap) == 1:
        token = next(iter(overlap))
        if not token.isascii():
            # 同一动作的不同对象，例如两类物品均可寄存，动作本身不足以认定对象。
            parts = _WORD.findall(_ZH_IGNORE.sub(" ", request))
            if not any(part.lstrip("在于请查给我仅限")[:2] == token for part in parts):
                return False
    places = set(_PLACE.findall(request))
    row_places = set(_PLACE.findall(text))
    if places and row_places and places.isdisjoint(row_places):
        return False
    first, last = dates_in_row[0], dates_in_row[-1]
    prefix = _CLAUSE.split(text[: first.start])[-1]
    suffix = _CLAUSE.split(text[last.end :])[0]
    if len(dates_in_row) == 1 and prefix.strip() == "effective from":
        follow = _CLAUSE.split(text[last.end :])
        if (
            len(follow) >= 2
            and re.fullmatch(r" for [a-z -]+", suffix)
            and re.search(r"\bfrom that date\b", follow[1])
            and (_terms(follow[1], []) & overlap) - _GENERIC
        ):
            return True
    before = text[: first.start]
    if before.removesuffix(prefix).endswith(";"):
        if temporal_clause(prefix, suffix):
            previous = _CLAUSE.split(before)[-2]
            body, named = notice_subject(request, previous)
            if body and (_terms(body, []) & overlap) - _GENERIC:
                return True
            return None if body and named else False
    elif is_label(prefix, suffix):
        previous = _CLAUSE.split(text[: first.start])[-2:-1]
        prefix = " ".join(previous) + " " + prefix
    if len(prefix) + len(suffix) < first.start + len(text) - last.end:
        return bool((_terms(prefix + " " + suffix, []) & overlap) - _GENERIC)
    return True


def _bounds(text: str, stamps: list[Stamp]) -> tuple[tuple[str, Stamp], ...]:
    if len(stamps) == 2:
        bounds = interval(text, stamps[0], stamps[1])
        if bounds and (pair := shared_year(*stamps)):
            return ((bounds[0][0], pair[0]), (bounds[1][0], pair[1]))
        return ()
    if len(stamps) == 1:
        op = relation(text, stamps[0])
        if op:
            return ((op, stamps[0]),)
    return ()


def _eligible(rule: _Rule, target: Stamp) -> bool:
    for op, limit in rule.bounds:
        value = target.key() if limit.year else (0, target.month, target.day)
        if not _COMPARE[op](value, limit.key()):
            return False
    return True


def _target(stamps: list[Stamp], day: str | None) -> Stamp | None:
    if day is None:
        return stamps[0] if stamps else None
    try:
        d = date.fromisoformat(day)
    except ValueError:
        return None
    if stamps and stamps[0].key(d.year) != (d.year, d.month, d.day):
        return None
    return Stamp(0, 0, d.year, d.month, d.day)


def wants(query: str, *, day: str | None = None) -> bool:
    """有显式业务日或查询包含完整月日才需要检查条款。"""
    return bool(query.strip()) and (day is not None or has_date(folded(query)))


def decide(
    query: str, rows: Mapping[str, str], *, day: str | None = None
) -> tuple[str, ...] | None:
    """按完整行挑选生效证据。无可靠匹配时让常规检索处理，明确不适用时拒答。"""
    if not wants(query, day=day):
        return None
    request = folded(query)
    stamps = dates(request)
    if stamps is None or len(stamps) > 1:
        return None
    terms = _terms(request, stamps)
    if not terms:
        return None
    topic = request
    if stamps:
        topic = request[: stamps[0].start] + " " + request[stamps[0].end :]
    duty = duty_terms(topic)
    rules = []
    mismatched = False
    for key, raw in rows.items():
        text = expanded(folded(raw))
        limits = dates(text)
        if not limits or _UNCERTAIN.search(text):
            continue
        overlap = terms & _terms(text, limits)
        relevant = _relevant(topic, text, limits, overlap)
        if relevant is False:
            continue
        bounds = _bounds(text, limits)
        if bounds:
            if not compatible(topic, text) or not _same_item(topic, text):
                mismatched = True
                continue
            if duty and duty <= duty_terms(text, source=True):
                overlap = duty
            subject = _terms(text[: limits[0].start], [])
            rules.append(_Rule(key, bounds, overlap, subject, _site(text), relevant is None))
    if not rules:
        return () if mismatched else None
    if len(rules) > 1 and any(r.notice_only for r in rules):
        rules = [r for r in rules if not r.notice_only]
        if not rules:
            return ()
    target = _target(stamps, day)
    if not target:
        return ()
    # 先确定同一业务，再比较日期，不允许借用别的规则填补空档。
    best = max(len(rule.overlap) for rule in rules)
    related = [rule for rule in rules if len(rule.overlap) == best]
    if len({rule.overlap for rule in related}) != 1:
        return None
    # 同一主语、同一分界点的两侧必须一起比较，结果中的用词不决定适用日。
    if len(related) == 1:
        top = related[0]
        if top.subject & terms and len(top.bounds) == 1:
            direction, boundary = top.bounds[0]
            related.extend(
                r
                for r in rules
                if r.subject == top.subject
                and len(r.bounds) == 1
                and r.bounds[0][1].key() == boundary.key()
                and r.bounds[0][0][0] != direction[0]
            )
    if not target.year and any(d.year for r in related for _, d in r.bounds):
        return None
    if len({bool(d.year) for r in related for _, d in r.bounds}) > 1:
        return None
    if len({rule.site for rule in related if rule.site}) > 1:
        return ()
    matches = [rule for rule in related if _eligible(rule, target)]
    if not matches:
        return ()
    if len(matches) == 1:
        return (matches[0].key,)
    # 多次同向调整按最近生效日选择，不能依赖插入顺序消歧。
    # 完整业务日上同一事项出现多条适用证据时，不把冲突退回普通排序。
    conflict = () if target.year else None
    directions = {r.bounds[0][0][0] for r in matches if len(r.bounds) == 1}
    if len(directions) != 1 or any(len(r.bounds) != 1 for r in matches):
        return conflict
    choose = max if "g" in directions else min
    edge = choose(r.bounds[0][1].key() for r in matches)
    selected = [r.key for r in matches if r.bounds[0][1].key() == edge]
    return tuple(selected) if len(selected) == 1 else conflict
