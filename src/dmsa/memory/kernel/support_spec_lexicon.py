"""查询成分词典。问法仅触发规格，正文必须另经数值、单位和边界校验。"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

from dmsa.memory.kernel.evidence_models import FacetSpec
from dmsa.memory.kernel.relevance_intent import primary_question, subject_query

ASCII_WORD = re.compile(r"[A-Za-z]")


@dataclass(frozen=True)
class Component:
    """一个答案成分: ``cues`` 是查询里的问法, ``marks`` 是证据正文里的说法."""

    name: str
    label: str
    cues: tuple[str, ...]
    marks: tuple[str, ...]

    def asked_by(self, query: str) -> bool:
        """查询是不是在问这个成分: 中文问法按子串, 英文问法按整词 (不区分大小写)."""
        folded = query.casefold()
        for cue in self.cues:
            if ASCII_WORD.search(cue):
                if re.search(rf"(?<![A-Za-z0-9_]){re.escape(cue)}(?![A-Za-z0-9_])", folded):
                    return True
            elif cue in query:
                return True
        return False


AMOUNT = Component(
    "amount",
    "数额",
    (
        "上限",
        "额度",
        "限额",
        "预算",
        "金额",
        "价格",
        "费用",
        "标准",
        "多少",
        "几块",
        "几元",
        "limit",
        "limits",
        "cap",
        "budget",
        "allowance",
        "quota",
        "amount",
        "price",
        "cost",
        "fee",
        "rate",
        "how much",
        "how many",
        "standard",
    ),
    (
        "元",
        "¥",
        "￥",
        "$",
        "€",
        "yuan",
        "cny",
        "rmb",
        "usd",
        "dollar",
        "euro",
        "limit",
        "budget",
        "allowance",
        "quota",
        "cap",
        "上限",
        "额度",
        "限额",
        "预算",
        "金额",
        "价格",
        "标准",
    ),
)
_EXPIRY_WORDS = ("until", "expire", "expires", "expired", "expiry", "deadline")
VALIDITY = Component(
    "validity",
    "期限",
    (
        "有效期",
        "有效",
        "到期",
        "截止",
        "过期",
        "期限",
        "valid",
        "until",
        "expire",
        "expiry",
        "deadline",
        "due",
    ),
    (*_EXPIRY_WORDS, "有效期", "到期", "截止", "过期", "期限"),
)
_NOUN_CUES = ("exception", "exceptions")
EXCEPTION = Component(
    "exception",
    "例外与限制",
    (*("例外", "除外", "不适用", "限制", "except", "only", "unless", "not apply"), *_NOUN_CUES),
    (
        "only",
        "except",
        "does not apply",
        "do not apply",
        "not apply",
        "unless",
        "limited to",
        "仅",
        "只限",
        "只针对",
        "例外",
        "除外",
        "不适用",
    ),
)
COMPONENTS: tuple[Component, ...] = (AMOUNT, VALIDITY, EXCEPTION)
# “有例外”只提示问题类型，不能充当例外的具体条款。
BRINGS_EXCEPTIONS = ("amount", "validity")


def _marks(words: Sequence[str]) -> tuple[str, ...]:
    """英文说法给出几种大小写写法 (03 按正文逐字匹配), 中文说法原样."""
    found: list[str] = []
    for word in words:
        if ASCII_WORD.search(word):
            found.extend((word, word.capitalize(), word.upper()))
        else:
            found.append(word)
    return tuple(dict.fromkeys(found))


def components(query: str, dictionary: Sequence[Component] = COMPONENTS) -> tuple[FacetSpec, ...]:
    """查询里问到 (或按惯例随之而来) 的答案成分, 各成一个子问题面.

    查询没有问到任何成分时返回空, 规格退回只有查询词; ``dictionary`` 可换成领域自己的
    一张表 (传入空序列即关闭词典)。
    """
    asked = {component.name for component in dictionary if component.asked_by(query)}
    if asked & set(BRINGS_EXCEPTIONS):
        asked.add("exception")
    specs: list[FacetSpec] = []
    for component in dictionary:
        if component.name in asked:
            specs.append(
                FacetSpec(component.name, keywords=_marks(component.marks), label=component.label)
            )
    return tuple(specs)


__all__ = [
    "AMOUNT",
    "BRINGS_EXCEPTIONS",
    "COMPONENTS",
    "EXCEPTION",
    "VALIDITY",
    "Component",
    "components",
    "query_specs",
]


_TOKEN = re.compile(r"[A-Za-z][A-Za-z'-]+|\d+(?:\.\d+)?|[\u4e00-\u9fff]+")
_CJK_SPLIT = re.compile(
    r"[的了吗呢吧啊呀是在有和与及或也对就被把从到对于关于请问多少什么哪怎样如何还是能否可以"
    r"需要应该是否已经]"
)
_STOP_WORDS = (
    "a an the is are was were be been being am do does did what which who whom whose how where "
    "when why of in on at to for from with by and or not it its this that these those i me my "
    "we our you your"
)
_ENGLISH_STOP = frozenset(_STOP_WORDS.split())


def _variants(term: str) -> tuple[str, ...]:
    """英文词给出几种大小写写法 (03 按原文逐字匹配关键词)."""
    if not term[0].isascii():
        return (term,)
    return tuple(dict.fromkeys((term, term.capitalize(), term.upper())))


@dataclass(frozen=True)
class QueryComponent(FacetSpec):
    """保留问题的约束，用于组合时的绑定校验，不更改外部模型。"""

    query: str = ""


def query_specs(query: str, *, dictionary: bool = True) -> tuple[FacetSpec, ...]:
    """把查询切成子问题规格: 英文实词、数字与中文词段各是一个必需子问题.

    ``dictionary`` 打开时再按领域词典补上查询问到的答案成分 (数额 / 期限 / 例外);
    查询词与成分同名时只留成分那一条。关掉即回到只有查询词的规格。
    """
    query = subject_query(query)
    terms: list[str] = []
    for token in _TOKEN.findall(query.replace("’", "'")):
        if token[0].isascii() and not token[0].isdigit():
            lowered = token.casefold().removesuffix("'s")
            if len(lowered) >= 2 and lowered not in _ENGLISH_STOP:
                terms.append(lowered)
        elif token[0].isdigit():
            terms.append(token)
        else:
            terms.extend(piece for piece in _CJK_SPLIT.split(token) if len(piece) >= 2)
    extra = components(primary_question(query)) if dictionary else ()
    named = {spec.facet for spec in extra}
    words = tuple(
        FacetSpec(term, keywords=_variants(term), label=term)
        for term in dict.fromkeys(terms)
        if term not in named
    )
    return (
        *words,
        *(QueryComponent(s.facet, s.keywords, s.weight, s.required, s.label, query) for s in extra),
    )


def general_topics(text: str, query: str, specs: Sequence[FacetSpec]) -> set[str]:
    """未指名的英文通则须明确覆盖问题中的业务主题，不能拿异名对象或版本作通则。"""
    if re.search(r"\d|[¥￥$€]|\b(?:usd|yuan|rmb|eur|per)\b", query, re.I):
        return set()
    if re.search(r"\b[A-Z][a-z]+\b", text.removeprefix("The ")) or re.search(
        r"\b(?:table|version|only|except|v\d+)\b", text, re.I
    ):
        return set()
    topics = {
        s.facet
        for s in specs
        if s.facet.isascii()
        and s.facet not in AMOUNT.cues
        and s.facet not in {"exception", "amount", "validity"}
        and re.search(rf"\b{re.escape(s.facet)}\b", query)
    }
    if not topics or not all(re.search(rf"\b{re.escape(word)}\b", text, re.I) for word in topics):
        return set()
    return {
        "topic:" + word
        for word in topics
        | {
            s.facet
            for s in specs
            if s.facet in AMOUNT.cues and re.search(rf"\b{re.escape(s.facet)}\b", text, re.I)
        }
    }


def qualified_subject(query: str, line: str) -> bool:
    """对齐专名、计量范围和版本，拒绝从不同句子借主体。"""
    if re.search("住宿|酒店|房费", query) and not re.search("住宿|酒店|房费", line):
        return False
    for unit in ("每晚", "每人", "每天", "每月", "每次", "per night", "per day"):
        if unit in query.lower() and unit not in line.lower():
            return False
    for word in re.findall(r"\b[A-Z][a-z]+\b", query):
        if word in {"What", "When", "How", "Which", "Is", "Does", "Can", "The", "Table"}:
            continue
        if not re.search(rf"(?<![a-z0-9_]){re.escape(word)}(?![a-z0-9_])", line, re.I):
            return False
    return True


def context_hint(text: str, query: str) -> bool:
    """允许明确指针、适用性和更正语句作背景，普通同主题片不能充当答案。"""
    if not (AMOUNT.asked_by(query) or VALIDITY.asked_by(query)):
        return False
    if re.match(r"\s*(?:修订|更正|例外|条款)\s*[a-z]+\d+\s*[:：]", text, re.I):
        return not re.search("住宿|酒店|房费", query) or qualified_subject(query, text)
    if not qualified_subject(query, text):
        return False
    if re.search(r"详见|参见|为准|另见|\b(?:see|refer to|applies|applicable)\b", text, re.I):
        return bool(related_terms(text, query) or re.search(r"\b[A-Z][a-z]+\b", text))
    return bool(re.search(r"\d+元", query) and re.search(r"改为\s*\d+元", text))


def related_terms(text: str, query: str) -> bool:
    """无词间空格的问法允许中文二字短语交集。"""
    return any(
        run[i : i + 2] in text
        for run in re.findall(r"[\u4e00-\u9fff]+", query)
        for i in range(len(run) - 1)
    )
