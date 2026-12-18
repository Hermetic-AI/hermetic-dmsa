"""自述有效期: 原文行自己写明「适用到哪一天为止」的文法.

事实索引只收录几种固定句式, ``My gym membership is valid from 2020-01-01 until
2024-12-31.`` 这类带明确起止日的陈述进不了 ``temporal_facts``。但一行里既然写明了
到哪天为止, 那天之后它就不再是现状 —— 这与事实的有效期是同一条规则, 只是把窗口从
行文字里读出来, 不经过事实索引 (续期之后旧期限不得再作现状交付)。

只认**主语自述有效期**的谓词 (有效 / 适用 / 生效 / 有效期 …)。「我 2020 年在东京
待了两周」这类带日期的过去事件不是有效期, 不受影响; 「每月 20 元, 2020 至 2024 年」
这类带窗口的状态陈述 (成本、价格) 需要事实索引的关系词表才能与事件区分, 这里不认。
只在证据状态开关打开时参与核对 (:mod:`support_claims` 与 :mod:`support_lines`)。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, timedelta

from dmsa.memory.kernel.support_rules import plain

_ISO = r"\d{4}-\d{1,2}-\d{1,2}"
_ZH_DATE = r"\d{4}\s*年\s*\d{1,2}\s*月\s*\d{1,2}\s*日"
_ANY_DATE = rf"(?:{_ISO}|{_ZH_DATE})"
# 行里可能出现日期的记号: 没有记号的行不必做文法识别。
_MARK = re.compile(rf"{_ISO}|\d{{4}}\s*年|有效期")
# 切片正文的 SQL 预筛 (只读定位列、不取正文时使用): 命中其一才值得把消息正文读出来。
DATE_LIKES = ("%____-__-__%", "%____年%月%日%", "%有效期%")

# 主语: 1–8 个不含标点的词; 首词不能是疑问、条件连词或代词 (「If the pass was valid
# until …」说的是假设)。与 :mod:`support_rules` 的主语同一口径, 取最短匹配。
_EN_HEAD = (
    r"(?!(?:was|were|is|are|has|have|had|did|does|do|will|can|could|should|shall|may|might|"
    r"if|when|unless|although|though|because|since|i|we|you|he|she|they|it)\b)"
    r"[A-Za-z0-9][\w'’\-]*(?:\s+[A-Za-z0-9][\w'’\-]*){0,7}?"
)
_UNTIL = r"(?:until|through|till|to)\s+(?P<end>%s)"
_END = r"(?:until|through|till)\s+(?P<end>%s)"
_RANGE = r"from\s+(?P<start>%s)\s+(?:until|through|till|to)\s+(?P<until>%s)"
# 同一条正则里组名不能重复, 只给起点 / 终点的组分别起名, 取值时再归并。
_WINDOW = f"{_RANGE % (_ISO, _ISO)}|{_UNTIL % _ISO}"
_SPAN = f"{_RANGE % (_ISO, _ISO)}|{_END % _ISO}"
_BE = (
    r"(?:is|are|was|were|will\s+be|remains?|remained|stays?|stayed|became|becomes|"
    r"has\s+been|have\s+been)"
)
# 「runs / lasts until」兼有「生效至」与「举行 / 持续了」两种读法 (会议、活动也这样写),
# 按句式分不开, 一律不认 —— 把带区间的过去事件当成过期规则剔除是误停。
_EN_WINDOWS = tuple(
    re.compile(rf"^{_EN_HEAD}\s+{predicate}", re.I)
    for predicate in (
        rf"{_BE}\s+(?:only\s+)?valid\s+(?:{_WINDOW})",
        rf"(?:applies|applied)\s+(?:{_SPAN})",
        rf"(?:is|are|was|were|became|becomes)\s+effective\s+{_RANGE % (_ISO, _ISO)}",
        rf"(?:takes?|took)\s+effect\s+(?:{_WINDOW}|from\s+(?P<begin>{_ISO}))",
    )
)
# 中文写法。自 … 起至 … 止后面必须跟「有效 / 生效 / 适用」: 「自 1 月 1 日起至 1 月 14 日止
# 在东京出差」是带区间的过去事件, 不是有效期。
_ZH_WINDOWS = (
    re.compile(
        rf"有效期(?:间)?(?:为|是|:|：)?\s*(?:自|从)\s*(?P<start>{_ANY_DATE})\s*(?:起)?\s*"
        rf"(?:至|到|直到|~|～|—|–|-)\s*(?P<until>{_ANY_DATE})"
    ),
    re.compile(rf"有效期(?:间)?\s*(?:至|到|截止(?:至|到)?|截止)\s*(?P<end>{_ANY_DATE})"),
    re.compile(
        rf"(?:自|从)\s*(?P<start>{_ANY_DATE})\s*起\s*(?:,|，)?\s*(?:至|到|直到)\s*"
        rf"(?P<until>{_ANY_DATE})\s*(?:止|为止)?\s*(?:有效|生效|适用)"
    ),
    re.compile(rf"(?:至|到)\s*(?P<end>{_ANY_DATE})\s*(?:止|为止)?\s*(?:有效|生效|适用)"),
)


@dataclass(frozen=True)
class Validity:
    """一行自述的有效期: 左闭右开 (与事实索引同一口径), 空串表示该侧无界."""

    start: str
    until: str


def _iso(value: str | None) -> str:
    """把 2024-1-5 / 2024年1月5日 统一成 ISO 日期; 不是合法日历日期时按没写处理."""
    if not value:
        return ""
    parts = [int(part) for part in re.findall(r"\d+", value)]
    try:
        return date(parts[0], parts[1], parts[2]).isoformat()
    except (ValueError, IndexError):
        return ""


# 未声明包含时保持原有的右开边界。只接受紧随终点的日期限定。
_INCLUDED = re.compile(
    r"^\s*[,，]?\s*[（(]?\s*(?:(?:含|包括|包含)(?:首尾(?:两[日天])?|两[日天]|"
    r"(?:截止|到期)?(?:当日|当天|日)|末日)|含(?=\s*[）)])|inclusive\b)"
    r"(?=\s*(?:[）),，。.;；]|$))",
    re.I,
)
_POSTFIX = re.compile(
    rf"\s*[,，]\s*(?P<start>{_ANY_DATE})\s*(?:正式)?(?:生效|开始|启用)\s*[,，]\s*"
    rf"(?P<end>{_ANY_DATE})\s*(?:当日|当天)?(?:结束|届满|日终)(?:时)?(?:到期|失效|终止)?\s*"
)


def _after(day: str) -> str:
    """将明确包含的末日换为右开终点。最大日期不扩成无界。"""
    value = date.fromisoformat(day)
    return (value + timedelta(days=1)).isoformat() if value < date.max else day


def trailing_validity(tail: str) -> Validity | None:
    """只接受紧接同一断言的完整日期补语，不跨其他子句反向套用。"""
    match = _POSTFIX.fullmatch(tail)
    if not match:
        return None
    start, end = _iso(match["start"]), _iso(match["end"])
    if not start or not end or start > end:
        return None
    return Validity(start, _after(end))


def _window(found: re.Match[str] | None) -> Validity | None:
    """从一次匹配里取起止日; 两侧都没写出合法日期时视为没有有效期."""
    if found is None:
        return None
    start = _iso(found.groupdict().get("start") or found.groupdict().get("begin"))
    until = _iso(found.groupdict().get("until") or found.groupdict().get("end"))
    if until and _INCLUDED.match(found.string[found.end() :]):
        until = _after(until)
    return Validity(start, until) if start or until else None


def validity_window(text: str) -> Validity | None:
    """自述有效期的行返回它的起止日, 否则返回 None."""
    if not _MARK.search(text):
        return None
    body = plain(text)
    for pattern in _EN_WINDOWS:
        found = _window(pattern.match(body))
        if found is not None:
            return found
    for pattern in _ZH_WINDOWS:
        found = _window(pattern.search(body))
        if found is not None:
            return found
    return None


def in_window(window: Validity, day: str) -> bool:
    """有效期在 ``day`` 是否成立 (左闭右开, 空串表示无界)."""
    return (not window.start or window.start <= day) and (not window.until or window.until > day)


__all__ = ["DATE_LIKES", "Validity", "in_window", "validity_window"]
