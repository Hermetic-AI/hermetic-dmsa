"""区分检索要求与事实条件。只从查询和单句提取可核对的词，不维护实体表。"""

from __future__ import annotations

import re

from dmsa.memory.kernel.record_attribute import attribute_match
from dmsa.memory.kernel.relevance_english import predicate_answer, strip_output
from dmsa.memory.kernel.relevance_policy import (
    chinese_fields,
    directives,
    excluded_scope,
    policy_answer,
)
from dmsa.memory.kernel.relevance_records import record_match
from dmsa.memory.kernel.verbatim_intent import clean_query, complete_required, without_suffix

_COMMAND = re.compile(
    r"^(?:please\s+)?(?:(?:only|just)\s+)?"
    r"(?:give|return|show|quote|copy|provide|list|find|retrieve|extract|tell|report|get)"
    r"\s+(?:(?:only|just)\s+(?!(?:if|for|when|after|before)\b))?|^(?:请)?(?:(?:只|仅)(?:要|查|取|给出?|列出?)|(?:只|仅)?(?:摘录|摘出|列出|抄出|抄录|给出|提供|查询))",
    re.I,
)
_EMPTY = re.compile(r"留空|返回空|\b(?:empty|nothing|blank)\b", re.I)
_QUALIFIER = re.compile(
    r"\b(?:conditions?|qualifier|restriction|qualification|limitation|threshold)\b|条件|限制|资格"
)
_RULE = re.compile(
    r"\b(?:only|unless|except|if|with|requires?|on|after|before|when)\b|仅|须|限|至少|条件|凭", re.I
)
_WORD = re.compile(r"[a-z]+(?:-[a-z]+)*")
_IGNORE_WORDS = (
    "what when which who where how do does did is was are be of the an for this my "
    "to at on and with in that only or its their just me by can i a please applicable applies s"
)
_IGNORE = frozenset(_IGNORE_WORDS.split())


def subject_query(query: str) -> str:
    """去掉明确面向返回格式的指令，保留事实中的 only for / only if。"""
    query = clean_query(query)
    core = strip_output(without_suffix(directives(query)[0]))
    if re.match(r"^return\s+(?!the\b|only\b|just\b|my\b|all\b)", core, re.I):
        return core
    cleaned = _COMMAND.sub("", core, count=1)
    if cleaned != core:
        cleaned = re.sub(r"\s+only(?=[.?!]?$)", "", cleaned, flags=re.I)
    return cleaned or core


def terms(text: str) -> set[str]:
    """英文按整词和保守复数还原，不做任意前缀匹配。"""
    return {
        word[:-1]
        if len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "us", "is"))
        else word
        for word in _WORD.findall(text.casefold())
        if word not in _IGNORE
    }


_DEFAULT = re.compile(r"\b(?:default|standard|normally|generally)\b|默认|通则|一般规定", re.I)
_ATTACHMENT = re.compile(r"附件|归档|\b(?:attachment|appendix|archive)\b", re.I)
_FIELDS = re.compile(r"\b(?:fee|limit|cap|amount|price|threshold|period|cost|deadline)\b", re.I)

_END = re.compile(
    r"\b(?:closes?|ends?|expires?|(?:is\s+)?due|deadline\s+(?:is|falls))\s+(?:on\s+|by\s+)?", re.I
)
_CALENDAR = re.compile(
    r"(?i:(?:mon|tues|wednes|thurs|fri|satur|sun)day|"
    r"\d{4}[-/]\d{1,2}[-/]\d{1,2}|(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)\w*\s+\d{1,2})\b"
    r"|(?:[A-Z][a-z]+(?:'s)?\s+){1,4}Day\b"
)
_HOUR = re.compile(
    r"(?:\d{1,2}(?::\d{2}| ?[ap]m)|noon|midnight|dawn|dusk|daybreak|sunrise|sunset)\b", re.I
)


def _deadline(core: str, line: str) -> bool:
    """期限可用终止动作加日历时间表述，不能从同主题的开始日借值。"""
    if not re.search(r"\bdeadline\b", core, re.I):
        return False
    subject = terms(core) - {"deadline"}
    for clause in re.split(r"[,;.!?]|\band\b", line):
        if re.search(r"\bdeadline\b", clause, re.I):
            keys = terms(clause)
            common = subject & keys
            if (
                subject
                and (
                    subject <= keys
                    or (
                        "applicable" in core.casefold()
                        and _DEFAULT.search(clause)
                        and len(common) >= 2
                    )
                )
                and any(
                    _CALENDAR.match(clause, m.end())
                    for m in re.finditer(r"\b(?:is|of|on|by)\s+", clause, re.I)
                )
            ):
                return True
        match = _END.search(clause)
        if match and subject and terms(clause[: match.start()]) - {"deadline"} == subject:
            return bool(_CALENDAR.match(clause, match.end()))
    return False


def _absent(core: str, line: str) -> bool:
    """显式缺证留空时同时要求对象和所问属性，禁止从相邻字段代答。"""
    if re.search(
        r"\b(?:unknown|unspecified|pending|tbd|not (?:listed|provided|recorded))\b"
        r"|未记载|未记录|待定|暂无",
        line,
        re.I,
    ):
        return False
    if (decision := policy_answer(core, line)) is not None:
        return decision
    if re.search(r"[\u4e00-\u9fff]", core):
        return chinese_fields(core, line)
    if (direct := predicate_answer(core, line)) is not None:
        return direct
    words = terms(re.sub(r"^which person\b", "", core, flags=re.I))
    if "deadline" in words and _deadline(core, line):
        return True
    attribute = re.search(r"\s+(time|colou?r|shade|hue)[.?]?$", core, re.I)
    if attribute and len(words) >= 3:
        # 省略属性名时，必须由完整复合主语直接引出属性值。
        subject = re.sub(r"^the\s+", "", core[: attribute.start()], flags=re.I)
        prefix = rf"(?:the\s+)?{re.escape(subject)}\s+"
        if attribute[1].casefold() == "time":
            when = re.match(prefix + r"(?:is\s+)?at\s+", line, re.I)
            if when and _HOUR.match(line, when.end()):
                return True
        elif value := re.fullmatch(prefix + r"(?:is|appears|looks)\s+([a-z-]+)[.!]?", line, re.I):
            return not re.search(r"^(?:blank|empty|missing|none)$|.{2,}(?:ed|ing)$", value[1], re.I)
    return bool(words) and words <= terms(line)


def _subject_words(core: str) -> list[str]:
    """按原顺序保留主体实词。词形与候选用相同规则归一。"""
    return [stem for word in _WORD.findall(core.casefold()) for stem in terms(word)]


def _field_scope(core: str, line: str) -> bool | None:
    """优先绑定字段前的限定。量词前的多个定语允许省略末项，防止只凭通用名词命中。"""
    if re.search(r"\b(?:default|applicable)\b", core, re.I):
        return None
    focus = re.split(r"\band\b", core, flags=re.I)[0]
    field = _FIELDS.search(focus)
    if not field or _QUALIFIER.search(focus):
        return None
    words = _subject_words(focus[: field.start()])
    if not words:
        return None
    if (
        len(words) >= 3
        and re.search(r"\b\d+\s+(?:minutes?|hours?|days?|weeks?|months?|years?)\b", line, re.I)
        and field[0].casefold() == "period"
    ):
        words = words[:-1]
    return set(words) <= terms(line)


def scoped_match(query: str, line: str, *, evidence: bool = False) -> bool | None:
    """要求证据时，普通范围相符仅表示可继续检查，不能单独证明有答案。"""
    required = complete_required(query)
    query = clean_query(query)
    core = subject_query(primary_question(query))
    if excluded_scope(query, line):
        return False
    if (
        _ATTACHMENT.search(line)
        and not _ATTACHMENT.search(query)
        and (_FIELDS.search(core) or _QUALIFIER.search(core) or re.search("上限|金额|期限", core))
    ):
        return False
    if (record := record_match(query, line, require_complete=required)) is not None:
        return record
    if (attribute := attribute_match(query, line)) is not None:
        return attribute
    scope = _ordinary_scope(query, core, line, require_complete=required)
    return None if evidence and scope else scope


def _ordinary_scope(
    query: str, core: str, line: str, *, require_complete: bool = False
) -> bool | None:
    """一般属性的软匹配和范围否决。"""
    if (require_complete or _EMPTY.search(query)) and core != query:
        return any(_absent(core, s) for s in re.split(r"(?<=[。！？;\n])|(?<=\.)\s+", line))
    if core == query:
        return None
    if "?" in core and re.search(r"\bonly\b", query, re.I):
        obj = re.search(r"\b(?:at|on|during|in|for|after|before|to)\s+([^?]+)\?", core, re.I)
        if obj:
            scope = terms(obj[1])
            if scope:
                return scope <= terms(line) or bool(_DEFAULT.search(line) and scope & terms(line))
    if "？" in core and re.search("场景|情境|情况", query):
        context = re.split("我|时|的", re.sub("^我(?:一般|通常|平常|常常)?", "", core))[0]
        if len(context) >= 2 and context in line:
            return True
        if len(context) >= 2 and not re.search("哪|什么|谁|怎样", context):
            return False
    if _FIELDS.search(core):
        return _field_scope(core, line)
    if re.search(r"\band\b", core, re.I) and _QUALIFIER.search(core):
        focus = re.split(r"\band\b", core, flags=re.I)[0]
        words = _subject_words(focus)
        if words and words[0] not in terms(line):
            return False
    if re.search("比例|百分比", core) and re.search(r"\d+[%％]", line):
        return core[:2] in line
    return None


def extra_support(core: str, line: str) -> bool:
    """只对明确条件、并列属性或期限表达开放额外证据，不给主题行伪造金额。"""
    if _QUALIFIER.search(core) and _RULE.search(line):
        focus = re.split(r"\band\b", core, flags=re.I)[0]
        keys = terms(_FIELDS.sub("", focus))
        if keys and keys & terms(line):
            return bool(
                re.search(r"\b\d+(?:\.\d+)?\s+[a-z]+\b", line, re.I)
                or re.search(r"\b(?:only|unless|except|if)\b", line, re.I)
            )
        if "人数" in core and re.search(r"\d+\s*人", line):
            return core[:3] in line
    if "截止" in core and re.search("和|、|及", core):
        return any(len(t) >= 2 and t in line for t in re.split("和|、|及", core.rstrip("？")))
    return _deadline(core, line)


def primary_question(query: str) -> str:
    """将明确标注为可选的部分与首问分开。"""
    first, *rest = re.split(r"[.?!。？！,，]", query, maxsplit=1)
    if (
        rest
        and rest[0].strip()
        and re.search(
            r"\b(?:priorit\w*|first|optional|extras)\b|优先|先查|先给|先找|首要|必查", query, re.I
        )
    ):
        return first
    return query


def priority_hits(query: str, text: str) -> frozenset[str]:
    """明确优先时给主项单独记覆盖。"""
    first = primary_question(query)
    if first == query:
        return frozenset()
    keys = terms(subject_query(first)) - {"first", "priority", "prioritize"}
    if keys:
        covered = frozenset(
            "primary:" + w for w in keys if re.search(rf"\b{re.escape(w)}(?:s|d|ed)?\b", text, re.I)
        )
        # 优先查询物理量时，单位必须属于所问量纲且与主题同句。
        dimensions = keys & {"distance", "length", "width", "height"}
        topic = keys - dimensions
        if (
            dimensions
            and topic
            and any(
                topic <= terms(sentence)
                and re.search(
                    r"\b(?:\d+(?:\.\d+)?\s*[ckm]?m|(?:\d+(?:\.\d+)?|[a-z-]+)"
                    r"\s+(?:(?:kilo|centi|milli)?met(?:er|re)s?|miles?|feet|yards?|inches))\b",
                    sentence,
                    re.I,
                )
                for sentence in re.split(r"(?<=[.?!;])\s+", text)
            )
        ):
            return covered | {"primary:extent"}
        return covered
    main = re.sub("^(?:请)?(?:首要|优先|先|必)?(?:查|找|说|给)", "", first)
    return (
        frozenset({"primary:" + main[-2:]}) if len(main) >= 2 and main[-2:] in text else frozenset()
    )


def scope_hits(query: str, text: str) -> frozenset[str]:
    """具体适用对象优于普通通则，只有问题和行内明确提及时计入。"""
    if subject_query(query) == query:
        return frozenset()
    if re.search("比例|百分比", query) and re.search(r"\d+[%％]", text):
        return frozenset({"ratio"}) if subject_query(query)[:2] in text else frozenset()
    if "适用" in query:
        scope = subject_query(query).partition("适用")[0]
        if len(scope) >= 2 and scope in text:
            return frozenset({scope})
    if re.search(r"\b(?:applicable|applies|assigned)\b", query, re.I):
        group = re.search(r"\b(?:for|on|to)\s+([^?.]+)", query, re.I)
        if group and (scope_words := terms(group[1])) and scope_words <= terms(text):
            return frozenset("scope:" + w for w in scope_words)
    return frozenset()
