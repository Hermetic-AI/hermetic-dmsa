"""单值属性陈述的规则表: 中英文句式, 以及取值与生效时间的规范化.

只有规则与纯函数, 不碰数据库; 识别入口与粗筛在 :mod:`support_property_grammar`。
词表只有四类天然单值的属性 —— 名字、到期、时间、数额 (含上限 / 预算这类额度)。
"""

from __future__ import annotations

import re
from datetime import date

RELATION_NAME = "name"
RELATION_EXPIRY = "expiry"
RELATION_TIME = "time"
RELATION_PRICE = "price"

_ISO = r"\d{4}-\d{1,2}-\d{1,2}"
_MONTH = (
    r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|"
    r"Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"
)
_ORDINAL = r"\d{1,2}(?:st|nd|rd|th)"
_CLOCK = r"(?:\d{1,2}(?::\d{2})?\s?(?:am|pm)|\d{1,2}:\d{2})"
_WEEKDAY = r"(?:Mon|Tues|Wednes|Thurs|Fri|Satur|Sun)days?"
# 日期: ISO / 1st of March (2026) / March 1st (, 2026) / March 2026 / 2026 / March。
# 写到日时 (带年份) 整体算取值; 日序后面不能再接数字, 免得把「March 2030」截成「March 20」。
_DAY = (
    rf"{_ISO}|{_ORDINAL}\s+of\s+{_MONTH}(?:,?\s+\d{{4}})?"
    rf"|{_MONTH}\s+(?:the\s+)?\d{{1,2}}(?!\d)(?:st|nd|rd|th)?(?:,?\s+\d{{4}})?"
    rf"|{_MONTH}\s+\d{{4}}|\d{{4}}|{_MONTH}"
)
_TIME_VALUE = (
    rf"(?:(?:the\s+)?(?:{_DAY}|{_CLOCK}|tomorrow|today|next\s+{_WEEKDAY})"
    rf"|{_WEEKDAY}(?:\s+(?:at\s+)?{_CLOCK})?)"
)
_TIME_VALUE = rf"(?:{_TIME_VALUE})(?:\s+(?:on\s+)?(?:every\s+|each\s+)?{_WEEKDAY})?"
_PRICE_VALUE = r"(?:[$€£¥]\s*)?\d[\d,.]*(?:\s?(?:dollars?|euros?|yuan|RMB|USD|EUR|CNY|per\s+\w+))?"
_NAME_VALUE = r"(?:\"[^\"]+\"|[A-Z][\w'-]*(?:\s+[A-Z][\w'-]*){0,2}|[a-z]+-\d+)"
# 主语: 1–8 个不含标点的词; 首词不能是疑问、条件连词或代词。
_EN_HEAD = (
    r"(?!(?:was|were|is|are|has|have|had|did|does|do|will|can|could|should|shall|may|might|"
    r"if|when|unless|although|though|because|since|i|we|you|he|she|they|it)\b)"
    r"[A-Za-z0-9][\w'’\-]*(?:\s+[A-Za-z0-9][\w'’\-]*){0,7}?"
)
# 主语与谓语之间: 至少一个空白; 所有格写法 (「My dog's name is」) 的撇号紧跟主语。
_JOIN = r"(?:\s+|(?=['’]))"
# 主语与属性之间可带的更新说法: 「was renewed and (now)」。
_FILLER = r"(?:(?:was|were|has been|have been|got)\s+(?:[\w'’\-]+\s+){1,3}?(?:and\s+)?)"
_NOW = r"(?:(?:now|again|currently|no longer)\s+)*"
# 取值之后的尾巴: 日期、时刻与数额的取值本身就是完整的, 后面可以接任何补充; 名字的
# 取值是开放的词串, 只有在句末时间副词、标点或连词之后才能接补充。
_TAIL = r"[^?？]*$"
_NAME_TAIL = (
    rf"(?:\s+(?:now|again|currently))?(?:$|[.,;:—–]\s*|\s+(?:and|but|or|so|because|which|who)\b)"
    rf"{_TAIL}"
)
PRICE_NOUNS = (
    "fee", "fees", "price", "prices", "cost", "costs", "rent", "tuition", "tuitions", "charge",
    "charges", "rate", "rates", "salary", "salaries", "wage", "wages", "bill", "bills", "deposit",
    "deposits", "subscription", "subscriptions", "limit", "limits", "cap", "caps", "allowance",
    "allowances", "budget", "budgets", "quota", "quotas", "ceiling", "ceilings", "threshold",
    "thresholds", "maximum", "maximums",
)
_PRICE_NOUN = r"(?:" + "|".join(PRICE_NOUNS) + r")"
_MOVED = r"(?:was|were|has been|have been|got)\s+(?:moved|shifted|rescheduled|pushed|brought)"
# 额度的现状与更新说法: 「is」「changed to」「was raised to」「is now」。
_AMOUNT = (
    r"(?:is|was|is now|became|changed to|(?:was|were|got)\s+"
    r"(?:raised|increased|reduced|cut|lowered|lifted|revised|adjusted)\s+to|"
    r"has\s+(?:risen|increased|dropped|fallen|gone up|gone down)\s+to)"
)
EN_RULES: tuple[tuple[re.Pattern[str], str], ...] = tuple(
    (
        re.compile(
            rf"^(?P<subject>{_EN_HEAD}{suffix}){_JOIN}(?:{_FILLER})?{_NOW}{relation}\s+"
            rf"(?P<value>{value}){tail}",
            re.I,
        ),
        name,
    )
    for relation, value, name, suffix, tail in (
        (r"(?:is named|is called|['’]s\s+name\s+is)", _NAME_VALUE, RELATION_NAME, "", _NAME_TAIL),
        (r"expire(?:s|d)?(?:\s+(?:on|in|at))?", _DAY, RELATION_EXPIRY, "", _TAIL),
        (
            r"(?:is\s+(?:scheduled\s+|set\s+|planned\s+|booked\s+)?(?:on|at|for)"
            r"|starts?(?:\s+(?:on|at))?|begins?(?:\s+(?:on|at))?|ends?(?:\s+(?:on|at))?"
            rf"|is due(?:\s+(?:on|by))?|{_MOVED}\s+(?:back\s+|forward\s+)?to)",
            _TIME_VALUE,
            RELATION_TIME,
            "",
            _TAIL,
        ),
        (r"(?:costs?|is priced at|charges?)", _PRICE_VALUE, RELATION_PRICE, "", _TAIL),
        (_AMOUNT, _PRICE_VALUE, RELATION_PRICE, rf"\s+{_PRICE_NOUN}", _TAIL),
    )
)
_ZH_SUBJECT = r"(?!(?:因为|由于|如果|既然|虽然|但是|所以|而且|并且))[^\s，。！？,;:；：]{0,20}?"
_ZH_WEEKDAY = r"(?:周|星期)[一二三四五六日天]"
_ZH_DAYPART = r"(?:上午|下午|晚上|中午|早上|傍晚)?"
_ZH_CLOCK = r"(?:\d{1,2}[点时](?:\d{1,2}分)?(?:半)?|\d{1,2}:\d{2})"
_ZH_TIME = (
    r"(?:\d{4}年(?:\d{1,2}月(?:\d{1,2}日)?)?|\d{1,2}月\d{1,2}日|"
    rf"{_ZH_WEEKDAY}{_ZH_DAYPART}(?:{_ZH_CLOCK})?|{_ZH_DAYPART}{_ZH_CLOCK}|{_ZH_CLOCK}"
    r"|明天|今天|后天)"
)
_ZH_PRICE = r"(?:[¥￥]\s*)?\d[\d,.]*\s?(?:元|块|美元|万(?:元)?|港元|欧元)?"
_ZH_END = r"[。.]?$"
_ZH_UPDATE = r"(?:现在|已经|已|改)?"
_ZH_AMOUNTS = "价格|费用|收费|售价|月费|年费|押金|租金|学费|票价|上限|额度|预算|限额"
ZH_RULES: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(
            rf"^(?P<subject>{_ZH_SUBJECT}){_ZH_UPDATE}(?:叫|名为|叫做|叫作|的名字是)"
            rf"\s*(?P<value>[^\s，。！？,;:；：]{{1,20}}){_ZH_END}"
        ),
        RELATION_NAME,
    ),
    (
        re.compile(
            rf"^(?P<subject>{_ZH_SUBJECT})(?:的)?(?:到期日|到期时间)(?:为|是|到|至)"
            rf"\s*(?P<value>{_ZH_TIME}){_ZH_END}"
        ),
        RELATION_EXPIRY,
    ),
    (
        re.compile(rf"^(?P<subject>{_ZH_SUBJECT})(?P<value>{_ZH_TIME})(?:起)?到期{_ZH_END}"),
        RELATION_EXPIRY,
    ),
    (
        re.compile(
            rf"^(?P<subject>{_ZH_SUBJECT}){_ZH_UPDATE}(?:定在|改到|改期到|安排在|排在|挪到)"
            rf"\s*(?P<value>{_ZH_TIME}){_ZH_END}"
        ),
        RELATION_TIME,
    ),
    (
        re.compile(
            rf"^(?P<subject>{_ZH_SUBJECT})(?:的)?(?P<noun>{_ZH_AMOUNTS})"
            rf"(?:为|是|调整到|涨到|降到|改为|提高到|降低到)?\s*(?P<value>{_ZH_PRICE}){_ZH_END}"
        ),
        RELATION_PRICE,
    ),
)
# 句首的生效时间: 「From 2025」「since March 2026」「as of 2026-03-01」「自 2026 年 3 月起」。
SINCE_EN = re.compile(rf"^(?:from|since|as of|starting|beginning)\s+(?P<since>{_DAY})\s+", re.I)
SINCE_ZH = re.compile(
    r"^(?:自|从)(?P<since>\d{4}年(?:\d{1,2}月(?:\d{1,2}日)?)?|\d{1,2}月\d{1,2}日)起?"
)
_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
_DATED = (
    re.compile(
        rf"^(?P<month>{_MONTH})\s+(?P<day>\d{{1,2}})(?:st|nd|rd|th)?,?\s+(?P<year>\d{{4}})$",
        re.I,
    ),
    re.compile(
        rf"^(?P<day>\d{{1,2}})(?:st|nd|rd|th)?\s+of\s+(?P<month>{_MONTH}),?\s+(?P<year>\d{{4}})$",
        re.I,
    ),
)
_MONTH_YEAR = re.compile(rf"^(?P<month>{_MONTH})\s+(?P<year>\d{{4}})$", re.I)
_YEAR = re.compile(r"^(?P<year>\d{4})$")
_NUMERIC_DAY = re.compile(r"(?P<year>\d{4})-(?P<month>\d{1,2})-(?P<day>\d{1,2})")
_ZH_DAY = re.compile(r"(\d{4})年(?:(\d{1,2})月(?:(\d{1,2})日)?)?")


def _month(name: str) -> int:
    """月名 (可为缩写) 转成月份序号."""
    return next(i for i, short in enumerate(_MONTHS, 1) if name.casefold().startswith(short))


def _day(year: int, month: int, day: int) -> str:
    """合法日历日返回 ISO 写法, 否则返回空串."""
    try:
        return date(year, month, day).isoformat()
    except ValueError:
        return ""


def same_day(text: str) -> str:
    """把写到日的等价写法并成 ``YYYY-MM-DD``; 不是日期或不是合法日历日时原样返回."""
    found = _DATED[0].match(text) or _DATED[1].match(text)
    if found:
        return _day(int(found["year"]), _month(found["month"]), int(found["day"])) or text
    parts = _NUMERIC_DAY.fullmatch(text)
    if not parts:
        return text
    return _day(int(parts["year"]), int(parts["month"]), int(parts["day"])) or text


def effective_day(text: str) -> str:
    """句首生效时间转成 ISO 日期 (只写年、月时取第一天); 认不出时返回空串."""
    zh = _ZH_DAY.fullmatch(text)
    month_year = _MONTH_YEAR.fullmatch(text)
    year = _YEAR.fullmatch(text)
    parts = _NUMERIC_DAY.fullmatch(text)
    found = _DATED[0].match(text) or _DATED[1].match(text)
    if zh:
        return _day(int(zh[1]), int(zh[2] or 1), int(zh[3] or 1))
    if month_year:
        return _day(int(month_year["year"]), _month(month_year["month"]), 1)
    if year:
        return _day(int(year["year"]), 1, 1)
    if parts:
        return _day(int(parts["year"]), int(parts["month"]), int(parts["day"]))
    if found:
        return _day(int(found["year"]), _month(found["month"]), int(found["day"]))
    return ""


def value(raw: str) -> str:
    """去掉取值首尾的标点与句末的时间副词, 统一大小写、空白与日期写法."""
    text = raw.strip().rstrip("。.!！;；,，")
    text = re.sub(r"\s+(?:now|again|currently)$", "", text, flags=re.I)
    return same_day(" ".join(text.casefold().split()))


__all__ = [
    "EN_RULES",
    "PRICE_NOUNS",
    "RELATION_EXPIRY",
    "RELATION_NAME",
    "RELATION_PRICE",
    "RELATION_TIME",
    "ZH_RULES",
    "effective_day",
    "same_day",
    "value",
]
