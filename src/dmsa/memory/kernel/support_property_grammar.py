"""单值属性陈述的识别: 「某主体的某项属性是多少」, 以及句首写明的生效时间.

事实索引只收录几种固定句式, ``My passport expires in 2035.`` / ``My dog is named Bella
now.`` 这类陈述进不了 ``temporal_facts``, 于是主语相同的取值更替在事实、条款、状态与
自述有效期四条规则之外都碰不到。这里用一张小词表认出这类**单值属性** (名字、到期、
时间、数额): 同一 (主体, 属性) 只保留最新一档取值, 判定见 :mod:`support_lines`。

「喜欢 / 爱好」这类可以并列的偏好不收, 两句话不构成取代。取值必须像对应的类型 (时间、
数额或名字), 免得把 ``The office is on the third floor`` 这类互不相干的陈述当成同一属性
的两个取值; 主语首词是疑问、条件连词或代词的行不算陈述 (``If the pass expires …`` 是假设)。
句首的 ``From 2025 …`` / ``自 2026 年 3 月起 …`` 是取值的生效时间, 在此之前的回看仍按
当时的取值。规则表与取值规范化在 :mod:`support_property_rules`。
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from dmsa.memory.kernel.support_property_rules import (
    EN_RULES,
    PRICE_NOUNS,
    RELATION_EXPIRY,
    RELATION_NAME,
    RELATION_PRICE,
    RELATION_TIME,
    SINCE_EN,
    SINCE_ZH,
    ZH_RULES,
    effective_day,
    value,
)
from dmsa.memory.kernel.support_rules import normalize_subject, plain

# 粗筛用的词: 陈述里必然出现关系词或额度名词。逐条的锚定规则要回溯, 所以先把一行切成
# 词袋再查集合 (一次扫描加常数次查找), 把无关的行挡在外面 —— 读取路径的闸门会对候选
# 切片里的每一行调用文法。「moved」这类词单独出现时是事实句 (``Alice moved to Berlin``),
# 要和系动词一起出现才可能是改期。
_WORD = re.compile(r"[a-z]+")
_PLAIN_KEYS = frozenset(
    (*PRICE_NOUNS, "name", "named", "called", "scheduled", "set", "planned", "booked", "start",
     "starts", "begin", "begins", "end", "ends", "due", "expire", "expires", "expired", "expiring")
)
_MOVED_KEYS = frozenset(("moved", "shifted", "rescheduled", "pushed", "brought"))
_AUX_KEYS = frozenset(("was", "were", "has", "have", "got"))
_ZH_KEYS = "叫名到定排价费收售押租学票额算限"


@dataclass(frozen=True)
class Property:
    """一行里认出的单值属性陈述: 规范化后的主体、属性名、取值与生效日 (没写则为空串)."""

    subject: str
    relation: str
    value: str
    effective: str = ""


def _promising(body: str) -> bool:
    """这一行是否值得跑完整规则."""
    if any(mark in body for mark in _ZH_KEYS):
        return True
    words = set(_WORD.findall(body.casefold()))
    if words & _PLAIN_KEYS or ("is" in words and words & {"on", "at", "for"}):
        return True
    return bool(words & _MOVED_KEYS and words & _AUX_KEYS)


def _stated(
    body: str, rules: tuple[tuple[re.Pattern[str], str], ...], effective: str
) -> Property | None:
    """按一套语言的规则识别一行 (已剥掉句首的生效时间)."""
    for pattern, relation in rules:
        found = pattern.match(body)
        if found:
            # 价格句的属性名词 (「月费」「住宿上限」) 是主语的一部分, 不然不同的额度会撞键。
            return Property(
                normalize_subject(found["subject"]) + (found.groupdict().get("noun") or ""),
                relation,
                value(found["value"]),
                effective,
            )
    return None


def property_statement(text: str) -> Property | None:
    """单值属性的陈述行返回 (主体, 属性, 取值, 生效日), 否则返回 None."""
    body = plain(text)
    if not _promising(body):
        return None
    for since, rules in ((SINCE_EN, EN_RULES), (SINCE_ZH, ZH_RULES)):
        found = since.match(body)
        if found is None:
            stated = _stated(body, rules, "")
        else:
            effective = effective_day(found["since"])
            # 写了生效时间却认不出是哪一天: 不登记, 免得提前取代旧取值。
            stated = None if not effective else _stated(body[found.end() :], rules, effective)
        if stated is not None or found is not None:
            return stated
    return None


__all__ = [
    "RELATION_EXPIRY",
    "RELATION_NAME",
    "RELATION_PRICE",
    "RELATION_TIME",
    "Property",
    "property_statement",
]
