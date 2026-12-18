"""业务日期解析。无年份时只保留月日，不借用机器日期。"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import date

_MONTHS = "january february march april may june july august september october november december"
_MONTH = "|".join(m[:3] + "(?:" + m[3:] + ")?" for m in _MONTHS.split()) + "|sept"
_Z = "零〇一二三四五六七八九十两"
_ZNUM = rf"[\d{_Z}]"
_D = r"\d{1,2}(?:st|nd|rd|th)?"
_DATE = re.compile(
    rf"(?<![{_Z}\d])"
    rf"(?:(\d{{4}})[-/](\d{{1,2}})[-/](\d{{1,2}})(?!\d)"
    rf"|(?:({_ZNUM}{{4}})\s*年\s*)?({_ZNUM}{{1,3}})\s*月\s*({_ZNUM}{{1,3}})\s*[日号]"
    rf"|(?<![a-z])({_MONTH})\.?\s+({_D})(?![a-z\d]|[.,]\d\d?\b)(?:,?\s+(\d{{4}})(?!\d))?"
    rf"|({_D})\s+(?:of\s+)?({_MONTH})\.?(?![a-z])(?:,?\s+(\d{{4}})(?!\d))?)"
)
_DIGITS = str.maketrans("零〇一二三四五六七八九两", "001234567892")
_NUM_MONTH = {name[:3]: i for i, name in enumerate(_MONTHS.split(), 1)}


@dataclass(frozen=True)
class Stamp:
    """位置指向规范化匹配串，绝不用于切割或替换原文。"""

    start: int
    end: int
    year: int
    month: int
    day: int

    def key(self, year: int = 0) -> tuple[int, int, int]:
        """按公历年月日比较。"""
        return self.year or year, self.month, self.day


def folded(text: str) -> str:
    """统一全角数字、英文大小写及空白。"""
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def _number(token: str) -> int:
    value = token.translate(_DIGITS)
    if "十" not in value:
        return int(value)
    left, _, right = value.partition("十")
    return int(left or "1") * 10 + int(right or "0")


def _parse(m: re.Match[str]) -> Stamp | None:
    try:
        if m[1]:
            year, month, day = int(m[1]), int(m[2]), int(m[3])
        elif m[5]:
            year, month, day = _number(m[4] or "0"), _number(m[5]), _number(m[6])
        else:
            year = int(m[9] or m[12] or "0")
            month = _NUM_MONTH[(m[7] or m[11])[:3]]
            day = int(re.sub("[a-z]", "", m[8] or m[10]))
        if not year and (m[1] or m[4] or m[9] or m[12]):
            return None
        date(year or 2000, month, day)
    except ValueError:
        return None
    return Stamp(m.start(), m.end(), year, month, day)


_MONEY = re.compile(r"\s*(?:eur|usd|rmb|gbp|cny|jpy|[$€¥£]|元)(?![a-z]|\s*\d)")


def _sum(text: str, match: re.Match[str]) -> bool:
    """英文月份后单独的带单位数额不能当日期，保留『日期 EUR 金额』。"""
    return bool(match[7] and not match[9] and _MONEY.match(text, match.end()))


def dates(text: str) -> list[Stamp] | None:
    """日期不合法时不再把其中一部分当有效日期。"""
    result = []
    for m in _DATE.finditer(text):
        if _sum(text, m):
            continue
        parsed = _parse(m)
        if not parsed:
            return None
        result.append(parsed)
    return result


def has_date(text: str) -> bool:
    """查询预筛，仅完整月日可触发。"""
    return any(not _sum(text, m) for m in _DATE.finditer(text))


# 有效日限定可位于日期前后。只接受明确的适用性表述，排除首场、末班等事件。
_ZH_FIRST = r"(?:首(?:个|次)?|第一(?:个)?)"
_ZH_LAST = r"(?:最后(?:一?个|一)?|末个|最终)"
_ZH_DAY = r"(?:(?:有效|适用|执行|生效)(?:日期?|天)|天(?:有效|适用))"
_EN_DAY = r"(?:valid|effective|applicable) (?:day|date)|day of (?:validity|effect)"
_FIRST = rf"{_ZH_FIRST}{_ZH_DAY}|\bfirst (?:{_EN_DAY})"
_LAST = rf"{_ZH_LAST}{_ZH_DAY}|\b(?:last|final) (?:{_EN_DAY})"
_COPULA = r"(?:为|是| is| falls on)?"
_MIDNIGHT = r"(?:零时|零点|0点|00?:00)(?:整)?"
_START = (
    rf"(?:{_FIRST}){_COPULA}|"
    r"\b(?:start(?:s|ing)?|begin(?:s|ning)?|effective|from) "
    r"(?:at )?(?:midnight|00?:00|the start of (?:the )?day) on|"
    r"(?:生效|开始|启用|实施|施行|起始|接任|接替)(?:日期?|时间)?(?:为|是|于|自|从)?"
    r"|\b(?:effective|start|commencement) date(?: is| of)?"
    r"|\b(?:takes? effect|takes? over|begins?|starts?|valid from)(?: on| from)?"
)
_END = (
    rf"(?:{_LAST}){_COPULA}|"
    r"(?:执行|适用|持续)(?:至|到)|"
    r"\b(?:end(?:s|ing)?|expir(?:es?|ing)|terminat(?:es?|ing)) "
    r"after(?: (?:the )?(?:(?:full|entire) )?day of)?|"
    r"有效(?:期)?(?:至|到)|(?:截止|到期|届满|失效|终止)(?:日期?|时间)?(?:为|是|于|至|到)?"
    r"|\b(?:expiry|expiration|end) date(?: is| of)?|\b(?:expires?|ends?)(?: on)?"
)
_LABEL = re.compile(rf"(?:{_START}|{_END})\s*:?\s*$")
_INCL = re.compile(
    r"^[, (]*(?:含(?=[),.。; ]|$)|(?:含|包括)(?:截止|结束)?(?:当日|当天|本日|首尾)|"
    r"inclusive\b|included\b)"
)
_EXCL = re.compile(
    r"^[, (]*(?:不(?:含|包括)(?=[),.。; ]|(?:截止|结束)?(?:日|当日|当天)|本日|首尾|$)|"
    r"exclusive\b|excluded\b|"
    r"excluding(?: (?:that|the) (?:day|date)\b|(?=[),.]|$)))"
)
_HANDOVER = re.compile(r"\b(?:takes? over|assumes?|succeeds?|replaces?)\b")
_PREFIX = (
    ("le", _END),
    ("ge", _START),
    (
        "le",
        r"不晚于|截至|截止到?|\b(?:on (?:or|and) before|no later than|through|up to and including)",
    ),
    (
        "ge",
        r"不早于|\b(?:on (?:or|and) after|no earlier than|starting(?: on)?|beginning(?: on)?|"
        r"effective(?: as of| from| on)?|from|since|as of)",
    ),
    ("lt", r"早于|\b(?:before|prior to|earlier than|until)"),
    ("gt", r"晚于|\b(?:after|later than)"),
)
_SUFFIX = (
    ("le", rf"(?:为|是|is (?:the )?)?(?:{_LAST})"),
    ("ge", rf"(?:为|是|is (?:the )?)?(?:{_FIRST})"),
    ("lt", rf"(?:当日|当天)?(?:{_MIDNIGHT})?起(?:失效|作废|停止|取消|不再)"),
    ("lt", rf"(?:当日|当天)?{_MIDNIGHT}(?:失效|到期|终止)"),
    ("ge", rf"(?:当日|当天)?(?:{_MIDNIGHT})?(?:起|开始|正式生效)"),
    ("le", r"(?:当日|当天)?(?:及|或|和)(?:以|之)?前|(?:以|之)?前\s*\(含(?:当日|当天|本日)?\)|截止"),
    (
        "ge",
        r"(?:当日|当天)?(?:及|或|和)(?:以|之)?后|(?:以|之)?后\s*\(含(?:当日|当天|本日)?\)|"
        r"开始|起|(?:正式)?生效|(?:and |or )?(?:onwards?|later)\b",
    ),
    ("lt", r"(?:之|以)?前"),
    ("gt", r"(?:之|以)?后"),
)
_LEFT = [(op, re.compile(rf"(?:{pattern})\s*:?\s*$")) for op, pattern in _PREFIX]
_RIGHT = [(op, re.compile(pattern)) for op, pattern in _SUFFIX]


def is_label(prefix: str, suffix: str = "") -> bool:
    """独立的生效日标签可修饰同一原件内的上一句。"""
    if prefix.strip():
        return _LABEL.fullmatch(prefix.strip()) is not None
    return bool(re.fullmatch(rf"(?:为|是|is (?:the )?)(?:{_FIRST}|{_LAST})[.]?", suffix.strip()))


def _direction(text: str, stamp: Stamp) -> str | None:
    """只读紧邻日期的方向词，优先处理含当日的复合条件。"""
    left = text[: stamp.start].rstrip()
    right = text[stamp.end :].lstrip()
    if _ZH_FINISH.match(right):
        return "le"
    if marker := _EN_END.search(left):
        return "le" if marker["edge"] in ("end", "close") else "lt"
    if right.startswith(("前后", "左右")):
        return None
    if right.startswith(("(含)", "(含当日)", "(含当天)")):
        right = right.partition(")")[2].lstrip()
        if right.startswith(("前", "之前", "以前")):
            return "le"
        if right.startswith(("后", "之后", "以后")):
            return "ge"
    for op, suffix in _RIGHT:
        if suffix.match(right):
            return op
    for op, prefix in _LEFT:
        if prefix.search(left):
            return op
    if re.search(r"\bon$", left) and (
        _HANDOVER.search(text) or (left == "on" and re.search(r"\bauthori[sz]es?\b", right))
    ):
        return "ge"
    if left.endswith(("自", "从", "始于")):
        return "ge"
    return None


def relation(text: str, stamp: Stamp) -> str | None:
    """先辨起止方向，再按紧随日期的显式含当日或排除标记纠正开闭端。"""
    op = _direction(text, stamp)
    return inclusion(op, text[stamp.end :]) if op else None


def inclusion(op: str, tail: str) -> str:
    """区间与单一边界共用显式包含规则。"""
    if _EXCL.match(tail):
        return op[0] + "t"
    if _INCL.match(tail):
        return op[0] + "e"
    return op


# 只在完整的两个日期之间解析连接成分。不能越过其他事项去借用日期。
_LEFT_MARK = r"(?:正式)?(?:起|开始|实施|启用|生效|之后|以后)"
_RIGHT_MARK = r"(?:至|到|截止到?|截至|有效至|到期日(?:为)?|结束于)"
_ZH_LINK = re.compile(rf"(?P<start>{_LEFT_MARK})?\s*,?\s*(?:并|且)?\s*(?P<end>{_RIGHT_MARK})?")
_ZH_FINISH = re.compile(r"(?:当日|当天|日终|本日)?(?:结束|届满|到期|截止|为止|终止)")
_EN_LINK = re.compile(
    r"(?:and\s+)?(?:(?:expir(?:es?|ing)|end(?:s|ing)?|terminat(?:es?|ing))"
    r"(?:\s+(?:on|at))?|through|thru|to|up to(?: and including)?|until|"
    r"on or before|before|prior to)\b"
)
_END_OF = re.compile(
    r"(?:the )?(?P<edge>end|close|start|beginning|opening)"
    r"(?: of (?:business|day))? (?:of|on)"
)


_EN_END = re.compile(
    r"\b(?:until|through|up to|(?:expir(?:es?|ing)|end(?:s|ing)?) at)\s+" + _END_OF.pattern + r"$"
)


def interval(text: str, start: Stamp, stop: Stamp) -> tuple[tuple[str, Stamp], ...]:
    """识别同一事项的连续期限，分别求两端是否包含当天。"""
    link = text[start.end : stop.start].strip()
    tail = text[stop.end :].lstrip()
    left = relation(text, start)
    first = left or "ge"
    last = "le"
    if first not in ("gt", "ge"):
        return ()
    if link in {"-", "~", "–", "—"}:
        link = "to"
    if link == "and" and re.search(r"\bbetween\s*$", text[: start.start]):
        first = inclusion(first, tail)
    elif zh := _ZH_LINK.fullmatch(link):
        if not zh["end"] and not ((zh["start"] or left) and _ZH_FINISH.match(tail)):
            return ()
        if zh["start"] in ("之后", "以后"):
            first = "gt"
    elif en := _EN_LINK.match(link.lstrip(", ")):
        prep = en[0].removeprefix("and ")
        extra = en.string[en.end() :].strip()
        if not left and prep not in ("to", "through", "thru", "until"):
            return ()
        if extra:
            edge = _END_OF.fullmatch(extra)
            if not edge:
                return ()
            last = "le" if edge["edge"] in ("end", "close") else "lt"
        elif prep in ("until", "before", "prior to"):
            last = "lt"
    else:
        return ()
    return ((first, start), (inclusion(last, tail), stop))
