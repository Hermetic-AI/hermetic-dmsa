"""属性取值更替: 原文行里「某主体的某项属性是多少」的陈述, 后来者取代先前者.

事实索引只收录几种固定句式, ``My passport expires in 2035.`` / ``My dog is named Bella
now.`` 这类陈述进不了 ``temporal_facts``, 于是主语相同的取值更替在事实、条款、状态与
自述有效期四条规则之外都碰不到。这里用一张小词表认出这类**单值属性** (名字、到期、
时间、数额): 同一 (主体, 属性) 只保留最新取值, 取值被换掉的陈述不再作现状 —— 与事实层
的同键取代同一口径。

只收天然只能有一个取值的属性; 「喜欢 / 爱好」这类可以并列的偏好不收, 两句话不构成取代。
取值必须像对应的类型 (时间、数额或名字), 免得把 ``The office is on the third floor`` 这类
互不相干的陈述当成同一属性的两个取值。陈述行在扫描显式引用的同一趟里按写入版本登记进
``support_properties`` (只有证据状态开关打开才会扫描), 判定见 :mod:`support_lines`。
"""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass

from dmsa.memory.kernel.support_nodes import Node
from dmsa.memory.kernel.support_rules import normalize_subject, plain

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
_CLOCK = r"\d{1,2}:\d{2}(?:\s?(?:am|pm))?"
_WEEKDAY = r"(?:Mon|Tues|Wednes|Thurs|Fri|Satur|Sun)days?"
# 取值的类型: 到期日 / 时刻 / 数额 / 名字。
_EXPIRY_VALUE = rf"(?:{_ISO}|{_ORDINAL}\s+of\s+{_MONTH}|{_MONTH}\s+(?:the\s+)?{_ORDINAL}"
_EXPIRY_VALUE += rf"|{_MONTH}\s+\d{{4}}|\d{{4}}|{_MONTH})"
_TIME_VALUE = rf"(?:(?:the\s+)?(?:{_ISO}|{_ORDINAL}\s+of\s+{_MONTH}"
_TIME_VALUE += rf"|{_MONTH}\s+(?:the\s+)?{_ORDINAL}|{_CLOCK}|tomorrow|today|next\s+{_WEEKDAY}"
_TIME_VALUE += rf"|{_WEEKDAY}(?:\s+{_CLOCK})?)|(?:{_CLOCK})\s+on\s+{_WEEKDAY})"
_TIME_VALUE = rf"(?:{_TIME_VALUE})(?:\s+(?:on\s+)?(?:every\s+|each\s+)?{_WEEKDAY})?"
_PRICE_VALUE = r"(?:[$€£¥]\s*)?\d[\d,.]*(?:\s?(?:dollars?|euros?|yuan|RMB|USD|EUR|CNY|per\s+\w+))?"
_NAME_VALUE = r"(?:\"[^\"]+\"|[A-Z][\w'-]*(?:\s+[A-Z][\w'-]*){0,2}|[a-z]+-\d+)"
# 主语: 1–8 个不含标点的词; 首词不能是疑问、条件连词或代词 (「If the pass expires …」是假设)。
_EN_HEAD = (
    r"(?!(?:was|were|is|are|has|have|had|did|does|do|will|can|could|should|shall|may|might|"
    r"if|when|unless|although|though|because|since|i|we|you|he|she|they|it)\b)"
    r"[A-Za-z0-9][\w'’\-]*(?:\s+[A-Za-z0-9][\w'’\-]*){0,7}?"
)
# 主语与属性之间可带的更新说法: 「was renewed and (now)」「got moved to」。
_FILLER = r"(?:(?:was|were|has been|have been|got)\s+(?:[\w'’\-]+\s+){1,3}?(?:and\s+)?)"
_NOW = r"(?:(?:now|again|currently|no longer)\s+)*"
_PRICE_NOUN = (
    r"(?:fees?|prices?|costs?|rent|tuitions?|charges?|rates?|salaries|wages|bills?|"
    r"deposits?|subscriptions?)"
)
_EN_RULES: tuple[tuple[re.Pattern[str], str], ...] = tuple(
    (
        re.compile(
            rf"^(?P<subject>{_EN_HEAD}{suffix})\s+(?:{_FILLER})?{_NOW}{relation}\s+"
            rf"(?P<value>{value})[^?？]*$",
            re.I,
        ),
        name,
    )
    for relation, value, name, suffix in (
        (r"(?:is named|is called|['’]s name is)", _NAME_VALUE, RELATION_NAME, ""),
        (r"expire(?:s|d)?(?:\s+(?:on|in|at))?", _EXPIRY_VALUE, RELATION_EXPIRY, ""),
        (
            r"(?:is\s+(?:scheduled\s+|set\s+|planned\s+|booked\s+)?(?:on|at|for)"
            r"|starts?(?:\s+(?:on|at))?|begins?(?:\s+(?:on|at))?|ends?(?:\s+(?:on|at))?"
            r"|is due(?:\s+(?:on|by))?"
            r"|(?:was|were|has been|have been|got)\s+(?:moved|shifted|rescheduled|pushed|brought)"
            r"\s+(?:back\s+|forward\s+)?to)",
            _TIME_VALUE,
            RELATION_TIME,
            "",
        ),
        (r"(?:costs?|is priced at|charges?)", _PRICE_VALUE, RELATION_PRICE, ""),
        (
            r"(?:is|was|has\s+(?:risen|increased|dropped|fallen|gone up|gone down)\s+to)",
            _PRICE_VALUE,
            RELATION_PRICE,
            rf"\s+{_PRICE_NOUN}",
        ),
    )
)
_ZH_SUBJECT = (
    r"(?!(?:因为|由于|如果|既然|虽然|但是|所以|而且|并且))[^\s，。！？,;:；：]{0,20}?"
)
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
_ZH_RULES: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(
            rf"^(?P<subject>{_ZH_SUBJECT})(?:现在|已经|已|改)?(?:叫|名为|叫做|叫作|的名字是)"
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
            rf"^(?P<subject>{_ZH_SUBJECT})(?:现在|已经|已|改)?(?:定在|改到|改期到|安排在|排在|挪到)"
            rf"\s*(?P<value>{_ZH_TIME}){_ZH_END}"
        ),
        RELATION_TIME,
    ),
    (
        re.compile(
            rf"^(?P<subject>{_ZH_SUBJECT})(?:的)?(?P<noun>价格|费用|收费|售价|月费|年费|押金|租金|学费|票价)"
            rf"(?:为|是|调整到|涨到|降到)?\s*(?P<value>{_ZH_PRICE}){_ZH_END}"
        ),
        RELATION_PRICE,
    ),
)


@dataclass(frozen=True)
class Property:
    """一行里认出的单值属性陈述: 规范化后的主体、属性名与取值."""

    subject: str
    relation: str
    value: str


@dataclass(frozen=True)
class LatestProperty:
    """一个 (主体, 属性) 在某版本下的最新取值."""

    value: str
    node: str
    revision: int


def _value(raw: str) -> str:
    """去掉取值首尾的标点与句末的时间副词, 统一大小写与空白."""
    text = raw.strip().rstrip("。.!！;；,，")
    text = re.sub(r"\s+(?:now|again|currently)$", "", text, flags=re.I)
    return " ".join(text.casefold().split())


def property_statement(text: str) -> Property | None:
    """单值属性的陈述行返回 (主体, 属性, 取值), 否则返回 None."""
    body = plain(text)
    for pattern, relation in _EN_RULES:
        found = pattern.match(body)
        if found:
            return Property(
                normalize_subject(found["subject"]), relation, _value(found["value"])
            )
    for pattern, relation in _ZH_RULES:
        found = pattern.match(body)
        if found:
            # 价格句的属性名词 (「月费」) 是主语的一部分, 不然不同的费用会撞成同一个键。
            subject = found["subject"] + (found.groupdict().get("noun") or "")
            return Property(subject, relation, _value(found["value"]))
    return None


def index_properties(
    db: sqlite3.Connection, scope: str, mid: str, content: str, revision: int
) -> int:
    """把一条使用者消息里的属性陈述登记进索引, 返回新增行数 (重复扫描幂等)."""
    added = 0
    for line in content.splitlines():
        text = line.strip()
        stated = property_statement(text)
        if stated is None:
            continue
        row = (scope, Node.line(scope, mid, text).id, stated.subject, stated.relation, stated.value)
        cursor = db.execute(
            "INSERT OR IGNORE INTO support_properties VALUES(?,?,?,?,?,?)", (*row, revision)
        )
        added += cursor.rowcount > 0
    return added


def latest_property(
    db: sqlite3.Connection, scope: str, subject: str, relation: str, rev: int
) -> LatestProperty | None:
    """返回该 (主体, 属性) 不晚于版本 ``rev`` 的最新取值 (没有则为空)."""
    row = db.execute(
        "SELECT value,node,revision FROM support_properties WHERE user_id=? AND subject=? "
        "AND relation=? AND revision<=? ORDER BY revision DESC,node DESC LIMIT 1",
        (scope, subject, relation, rev),
    ).fetchone()
    return LatestProperty(str(row[0]), str(row[1]), int(row[2])) if row else None


__all__ = [
    "LatestProperty",
    "Property",
    "index_properties",
    "latest_property",
    "property_statement",
]
