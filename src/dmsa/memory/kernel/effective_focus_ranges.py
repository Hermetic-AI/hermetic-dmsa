"""日期省写仅在连续范围内补全，不借用查询日、邻行或系统年份。"""

from __future__ import annotations

import re
from dataclasses import replace
from datetime import date

from dmsa.memory.kernel.effective_focus_dates import _D, _MONTH, _ZNUM, Stamp, dates

_LINK = r"\s*(?:[-–—~]|to|through|until)\s*"
_ZH = re.compile(
    rf"(?P<month>{_ZNUM}{{1,3}}月)(?P<day>{_ZNUM}{{1,3}})[日号]?"
    rf"(?P<link>\s*(?:[-–—~至到])\s*)(?P<end>{_ZNUM}{{1,3}})[日号]"
)
_US = re.compile(
    rf"\b(?P<month>{_MONTH})\.? (?P<day>{_D})(?P<link>{_LINK})(?P<end>{_D})"
    r"(?![\da-z]|[./-]\d|\s*(?:eur|usd|gbp|元)\b)"
)
_UK = re.compile(rf"(?<![\d./-])(?P<day>{_D})(?P<link>{_LINK})(?P<end>{_D}) (?P<month>{_MONTH})\b")


def expanded(text: str) -> str:
    """只扩展比较用的文本，年月位置明确时才补齐同月的另一端。"""
    if "月" in text:
        text = _ZH.sub(r"\g<month>\g<day>日\g<link>\g<month>\g<end>日", text)
    if re.search(r"[a-z]", text) and (_UK.search(text) or _US.search(text)):
        # 两端都有月份时保留原写法，避免将跨月区间缩成同月。
        existing = dates(text)
        if existing is None or len(existing) >= 2:
            return text
        if not _UK.search(text):
            return _US.sub(r"\g<month> \g<day> \g<link> \g<month> \g<end>", text)
        return _UK.sub(r"\g<day> \g<month> \g<link> \g<end> \g<month>", text)
    return text


def shared_year(first: Stamp, last: Stamp) -> tuple[Stamp, Stamp] | None:
    """只对已确认的正序区间补同一年，跨年和无效闰日不得猜测。"""
    if bool(first.year) == bool(last.year):
        return first, last
    if (first.month, first.day) > (last.month, last.day):
        return None
    year = first.year or last.year
    try:
        date(year, first.month, first.day)
        date(year, last.month, last.day)
    except ValueError:
        return None
    return replace(first, year=year), replace(last, year=year)
