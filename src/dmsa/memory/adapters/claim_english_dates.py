"""英文断言的日期、月份与时刻: 起止窗口、月份 guard 与 24 小时制时刻.

只认写明的日期; 写得出日期却不合法 (2 月 30 日、25:00) 时按未找到处理, 不猜。时间区间
左闭右开 (到 3 月 7 日含当天, 右端点是 3 月 8 日); 只有起点时终点为空, 表示无界; 缺年份
时取调用方给的默认年份, 跨年的终点按「晚于起点」推一年。may 与情态动词同形: 只认大写的
May, 或介词之后的小写 may。
"""

from __future__ import annotations

import re
from datetime import date, timedelta

MONTHS = {
    "january": 1, "february": 2, "march": 3, "april": 4, "may": 5, "june": 6, "july": 7,
    "august": 8, "september": 9, "october": 10, "november": 11, "december": 12,
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "jun": 6, "jul": 7, "aug": 8, "sept": 9,
    "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}
_NAMED = "|".join(sorted((name for name in MONTHS if name != "may"), key=len, reverse=True))
# 月份后面不直接跟日号 (跟了就是日期, 由窗口表达)。
MONTH_RE = re.compile(rf"\b(?:{_NAMED})\b(?!\s+\d{{1,2}}\b)", re.I)
MAY_RE = re.compile(
    r"(?<!\S)May\b(?!\s+\d{1,2}\b)"
    r"|(?<!\S)(?:[Ii]n|[Ff]or|[Oo]f|[Ff]rom|[Ss]ince|[Dd]uring|[Uu]ntil)\s+may\b(?!\s+\d{1,2}\b)"
)
_DAY = r"(\d{1,2})(?!\d)(?:st|nd|rd|th)?"  # 日号后不能再接数字: April 2025 不是 4 月 20 日
MONTH_DAY = rf"(?:(\d{{4}})\s+)?({_NAMED}|may)\s+{_DAY}(?:\s*,?\s*(\d{{4}}))?"
_ISO_DAY = r"(\d{4}-\d{2}-\d{2})"
ISO_RANGE_RE = re.compile(rf"{_ISO_DAY}\s*(?:to|until|through|till|and)\s*{_ISO_DAY}")
ISO_POINT_RE = re.compile(r"(?:from|since|on|starting\s+(?:from|on)?)?\s*" + _ISO_DAY)
NAMED_RANGE_RE = re.compile(
    rf"(?:from|between)\s+{MONTH_DAY}"
    rf"\s*(?:to|until|through|till|and|[-–])"
    rf"\s*(?:({_NAMED}|may)\s+)?{_DAY}(?:\s*,?\s*(\d{{4}}))?",
    re.I,
)
NAMED_POINT_RE = re.compile(MONTH_DAY, re.I)
YEAR_FROM_RE = re.compile(
    r"(?:from|since|starting(?:\s+in)?|beginning(?:\s+in)?|effective\s+(?:from|in))\s+(\d{4})\b",
    re.I,
)
CLOCK_RE = re.compile(r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm|a\.m|p\.m)\b\.?", re.I)
BARE_CLOCK_RE = re.compile(
    r"\b(?:at|by|until|from|closes?|opens?)\s+(\d{1,2})(?::(\d{2}))?\b", re.I
)
WORD_CLOCK_RE = re.compile(
    r"\b(\d{1,2})\s*(?:in\s+the\s+(morning|afternoon|evening)|at\s+night|tonight)\b", re.I
)
NAMED_CLOCK_RE = re.compile(r"\b(noon|midnight)\b", re.I)


def month_of(text: str) -> int | None:
    """句中写明的月份 (后面不直接跟日号); 没有时为空."""
    found = MONTH_RE.search(text) or MAY_RE.search(text)
    if not found:
        return None
    return MONTHS[found.group(0).strip().split()[-1].lower()]


def clock(text: str) -> str:
    """第一处时刻, 写成 24 小时制 ``HH:MM``; 认不出或超出范围时为空串."""
    named = NAMED_CLOCK_RE.search(text)
    found = CLOCK_RE.search(text)
    if found:
        hour = int(found.group(1)) % 12 + (12 if found.group(3).lower().startswith("p") else 0)
        minute = int(found.group(2) or 0)
    else:
        found = WORD_CLOCK_RE.search(text)
        if found:
            morning = (found.group(2) or "").lower() == "morning"  # at night / tonight 按晚上算
            hour = int(found.group(1)) + (0 if morning or int(found.group(1)) >= 12 else 12)
            minute = 0
        else:
            found = BARE_CLOCK_RE.search(text)
            if found:
                hour, minute = int(found.group(1)), int(found.group(2) or 0)
            elif named:
                hour, minute = (12 if named.group(1).lower() == "noon" else 0), 0
            else:
                return ""
    return "" if hour > 23 or minute > 59 else f"{hour:02d}:{minute:02d}"


def _range(named: re.Match[str], default_year: int) -> tuple[date, date]:
    """「from March 3 to March 7」「between 3 March and 7 March」的起点与 (不含的) 终点."""
    year = int(named.group(1) or named.group(4) or default_year)
    start = date(year, MONTHS[named.group(2).lower()], int(named.group(3)))
    month = MONTHS[(named.group(5) or named.group(2)).lower()]
    day = int(named.group(6))
    later = (month, day) >= (start.month, start.day)  # 终点早于起点说明跨了年
    end = date(int(named.group(7) or year + (0 if later else 1)), month, day)
    return start, end + timedelta(days=1)


def extract_date_window(text: str, default_year: int) -> tuple[str, str, bool]:
    """提取子句的起止日期窗口; 返回 (valid_from, valid_to, found).

    未找到日期、或写得出日期却不合法 (2 月 30 日) 时三个值均为空 / False, 不猜。
    """
    iso_range = ISO_RANGE_RE.search(text)
    if iso_range:
        try:
            start = date.fromisoformat(iso_range.group(1))
            end = date.fromisoformat(iso_range.group(2)) + timedelta(days=1)
        except ValueError:
            return "", "", False
        return start.isoformat(), end.isoformat(), True
    named = NAMED_RANGE_RE.search(text)
    if named:
        try:
            start, end = _range(named, default_year)
        except ValueError:
            return "", "", False
        return start.isoformat(), end.isoformat(), True
    iso_point = ISO_POINT_RE.search(text)
    if iso_point:
        try:
            return date.fromisoformat(iso_point.group(1)).isoformat(), "", True
        except ValueError:
            return "", "", False
    point = NAMED_POINT_RE.search(text)
    if point:
        try:
            year = int(point.group(1) or point.group(4) or default_year)
            start = date(year, MONTHS[point.group(2).lower()], int(point.group(3)))
        except ValueError:
            return "", "", False
        return start.isoformat(), "", True
    since = YEAR_FROM_RE.search(text)
    if since:
        return f"{since.group(1)}-01-01", "", True
    return "", "", False


__all__ = [
    "MAY_RE",
    "MONTHS",
    "MONTH_DAY",
    "MONTH_RE",
    "clock",
    "extract_date_window",
    "month_of",
]
