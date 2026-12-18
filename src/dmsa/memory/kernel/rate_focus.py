"""在同一收费项目内核对适用对象，金额、计价单位和限制必须来自同一条。"""

from __future__ import annotations

import re
from collections.abc import Mapping
from unicodedata import normalize

_FIELD = re.compile(
    r"费|补贴|金额|标准|单价|价格|计价|价款|津贴|额度|"
    r"\b(?:fee|price|charge|rate|cost|amount|currency|subsidy|grant|rebate|allowance)\b"
)
_CURRENCY = r"(?:[$¥€£]|\b(?:eur|usd|cny|rmb|gbp)\b)"
_NUMBER = r"(?:\d+(?:[,.]\d+)*)"
_MONEY = re.compile(
    rf"{_CURRENCY}\s*{_NUMBER}|{_NUMBER}\s*(?:元|块|人民币|{_CURRENCY}|"
    r"(?:euros?|dollars?|pounds?|yuan)\b)"
)
_RATE = re.compile(r"[/／]\s*([\w-]+)|每(?:个|一)?([\w-])|\bper\s+([\w-]+)")
_REQUESTED_UNIT = re.compile(r"每(?:个|一)?([人次天月年件份笔套趟])|\bper\s+([a-z-]+)")
_NEGATED = re.compile(
    r"待定|作废|撤回|废止|不适用|未确认|暂停|不得|调整前|旧版|暂定|原为|取消|"
    r"\b(?:not|cancel\w*|withdrawn|revoked|proposed|former\w*|previous\w*|expired|pending)\b"
)
_PROMPT = re.compile(
    r"^(?:请|只|仅|帮我|我想|告诉我|给我|查一下|查询|查找|查|提供|列出|摘录|给出|关于|"
    r"适用于|针对|属于|适用|有关于|当前|现在)+"
)
_EN_PROMPT = re.compile(
    r"^(?:(?:please|only|give|find|show|quote|return|what|which|how much|is|are|the|"
    r"current|applicable|tell me|provide|list)\s+)+"
)
_JOINED = re.compile(r"多个|不同|以及|分别|对比|比较|、|或|\b(?:vs|and|or|compare|versus)\b")


def _text(value: str) -> str:
    """规范化仅用于比对，不参与原文渲染。"""
    return " ".join(normalize("NFKC", value).casefold().split())


def _parts(query: str) -> tuple[str, str] | None:
    """先分离询问的项目和对象，剔除输出说明，不以金额反推适用范围。"""
    first = re.split(r"[,?!;。]", query, maxsplit=1)[0].strip().rstrip(".")
    if _JOINED.search(first):
        return None
    if "的" in first:
        subject, _, topic = _PROMPT.sub("", first).partition("的")
        topic = re.sub(r"(?:多少(?:钱)?|是(?:什么|多少)|怎么算|是多少元|如何计算)$", "", topic)
        if re.fullmatch(r"[\u4e00-\u9fff]{2,12}", subject) and re.fullmatch(
            r"[\u4e00-\u9fff]{2,18}", topic
        ):
            return subject, topic
    topic, _, subject = _EN_PROMPT.sub("", first).partition(" for ")
    if all(re.fullmatch(r"[a-z-]{2,}(?: [a-z-]{2,}){0,5}", p) for p in (subject, topic)):
        return subject, topic
    return None


def wants(query: str, *, day: str | None = None) -> bool:
    """只对指定单一对象的金额问题做预筛，日期题交给日期规则。"""
    q = _text(query)
    if day or re.search(r"\d{4}[-年]|\d+月|\b(?:before|after|as of|until)\b", q):
        return False
    return bool(_FIELD.search(q) and _parts(q))


def _matches(text: str, subject: str, topic: str) -> bool:
    """主体须在同一条款的项目位置，排除近名和仅在例外中提及的对象。"""
    t, s = re.escape(topic), re.escape(subject)
    if subject.isascii():
        return bool(
            re.match(
                rf"^(?:(?:the )?{t}(?: for | / | \(){s}"
                r"(?=$| / | is | are | costs? |: |, |\))"
                rf"|for {s}, (?:the )?{t}(?![\w-])|{s} (?:pay|receive) (?:the )?{t}\b)",
                text,
            )
        )
    return bool(
        re.match(
            rf"^(?:{s}的?{t}|{t}(?:\({s}\)|(?:给|限|面向|针对){s}(?:的|为|每|按|可))"
            rf"|(?:面向|针对|适用于){s}的?{t})",
            text,
        )
    )


def decide(
    query: str, rows: Mapping[str, str], *, day: str | None = None
) -> tuple[str, ...] | None:
    """只选择唯一明确的整条原文，冲突、多金额或无法区分时不接管。"""
    q = _text(query)
    parts = _parts(q)
    if not parts or not wants(query, day=day):
        return None
    matched = []
    for key, raw in rows.items():
        text = _text(raw)
        if not _matches(text, *parts):
            continue
        if _NEGATED.search(text) or re.search(r"(?:(?<!\d)\.|[。!?;])\s*\w", text):
            return None
        prices = list(_MONEY.finditer(text))
        if len(prices) != 1:
            return None
        if re.search(r"计价单位|\brate unit\b", q) and not _RATE.search(text):
            return None
        unit = _REQUESTED_UNIT.search(q)
        if unit and (unit[1] or unit[2]) not in {
            value for m in _RATE.finditer(text) for value in m.groups() if value
        }:
            continue
        matched.append(key)
    return tuple(matched) if len(matched) == 1 else None
