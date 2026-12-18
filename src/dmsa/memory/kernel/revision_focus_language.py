"""单事实查询的语序归一和修订阶段标记，不解析或比较答案值。"""

import re

_LOOKUP = re.compile(
    r"^(?:(?:请|麻烦)?(?:帮我)?(?:查找|查询|查阅|查|核对|确认|告诉我)(?:一下|一查)?"
    r"|(?:please\s+)?(?:look\s+up|find|check|show(?:\s+me)?|tell\s+me|retrieve)\s+)",
    re.I,
)
_ATTRIBUTE = re.compile(
    r"^(?:which|what)\s+(.+?)\s+(?:applies\s+to|belongs\s+to|is\s+for|for|of)\s+(.+)$"
)
_QUESTION = re.compile(r"谁|哪|什么|多少|几点|几时|^(?:who|what|which|where|how|when)\b", re.I)
_ZH_DECISION = re.compile(
    r"(?:以(?=哪|谁)|(?:确|指|选|决)?定的?(?=是|为|哪|谁)|(?:当前|现在|目前|最终)(?=是|为|哪|谁))"
)
# 只接受直接支配谓语的终态标记。单独出现“最终”或“现在”不能证明覆盖。
_ZH_FINAL = re.compile(
    r"(?:最终|最后|现已|现正式|目前|现在)(?:已)?(?:确认为|确定为|选定为|定为|改为|调整为|为|是)"
)
_EN_FINAL = re.compile(
    r"\b(?:is|are)\s+(?:now|currently|finally)(?:\s+(?:confirmed|set|fixed)\s+(?:as|at|to))?\b"
    r"|\b(?:is|was|has been)\s+(?:finally\s+)?confirmed\s+as\b"
)
_ZH_NEXT = re.compile(r"(?:再次|再度|随后|之后|又)(?=调整至|更正为|改[为成到]|换[成为])")
_EN_NEXT = re.compile(r"\b(?:then|subsequently|later)\s+(?=changed|switched|moved|updated)")


def request(text: str) -> bool:
    """只接受明确查询或疑问，不把普通名词短语当查询。"""
    return bool(_QUESTION.search(text) or _LOOKUP.match(text))


def topic(text: str) -> str:
    """保留完整限定主体，把前置属性问句转为所属主体在前的形式。"""
    stripped = _LOOKUP.sub("", text.strip(), count=1).strip()
    if (match := _ATTRIBUTE.fullmatch(stripped)) and not re.search(
        r"\b(?:do|did|does|is|was|are|were)\b", match[1]
    ):
        return f"what is {match[2]} {match[1]}"
    if re.search(r"[\u3400-\u9fff]", stripped):
        if not _QUESTION.search(stripped) and stripped != text:
            return stripped + "是什么"
        return _ZH_DECISION.sub("", stripped, count=1)
    return stripped


def stage(text: str) -> tuple[str, str]:
    """将明确终态和后续修订归一为普通谓词，供严格主体匹配复用。"""
    for pattern, replace, kind in (
        (_ZH_FINAL, "改为", "final"),
        (_EN_FINAL, "changed to", "final"),
        (_ZH_NEXT, "", "next"),
        (_EN_NEXT, "", "next"),
    ):
        marker = pattern.search(text)
        if marker and text[: marker.start()].strip() and text[marker.end() :].strip():
            return pattern.sub(replace, text, count=1), kind
    return text, "ordinary"
