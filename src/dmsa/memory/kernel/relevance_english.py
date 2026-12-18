"""识别英文输出格式和直接谓词，不将任意同主题材料当作回答。"""

import re

_OUTPUT = re.compile(r"(?P<question>.+\?)\s+(?P<request>(?:[a-z-]+\s+){1,4})only[.!]?$", re.I)
_NAME = re.compile(r"^name\s+only\s+(?!(?:if|when|for|after|before|during)\b)", re.I)
_FORMAT = frozenset({"that", "the", "its", "answer", "name", "value", "text"})
_ORIGIN = re.compile(
    r"(?:the )?(?:country of )?origin of (?:the |my )?([a-z][\w -]{0,70})[.?!]?", re.I
)
_POWER = re.compile(r"what powers (?:the |my )?([a-z][\w -]{0,70})[.?!]?", re.I)
_NEGATIVE = re.compile(
    r"\b(?:no|never|not|without|formerly|previously|might|may|could|possibly|unknown|"
    r"unspecified|pending|missing|unavailable|uncertain|elsewhere|somewhere|tbd|undetermined|"
    r"the past|some country|some fuel|error|empty|none|its own|request|demand|time)\b",
    re.I,
)


def _stems(value: str) -> set[str]:
    """只处理重复提问中的名词、复数和常见施事后缀。"""
    words = set(re.findall("[a-z]+", value.casefold())) - _FORMAT
    return {re.sub(r"(?:er|or|s)$", "", w) if len(w) >= 5 else w for w in words}


def strip_output(query: str) -> str:
    """尾句回指问题时只去掉输出指令，保留重复的主体词和新增的业务限制。"""
    match = _OUTPUT.fullmatch(query)
    if match and _stems(match["request"]) <= _stems(match["question"]):
        return query[: match.end("request")].strip()
    return _NAME.sub("", query, count=1)


def predicate_answer(core: str, line: str) -> bool | None:
    """把问句属性与直接陈述对齐。产地不同于收货地，供能也不同于耗能数值。"""
    if match := _ORIGIN.fullmatch(core):
        predicate = (
            r"(?:(?:is|was) (?:made|produced|manufactured|assembled|grown|woven|created|"
            r"built|crafted) in|originates? (?:in|from)|comes? from)"
        )
    elif match := _POWER.fullmatch(core):
        predicate = r"(?:runs? on|operates? on|(?:is|was) powered by)"
    else:
        return None
    subject = re.escape(match[1].strip())
    found = re.fullmatch(
        rf"(?:the |my )?{subject} {predicate} ([\w-]+(?: [\w-]+){{0,5}})[.!]?",
        line.strip(),
        re.I,
    )
    if not found:
        return None
    return not _NEGATIVE.search(found[1])
