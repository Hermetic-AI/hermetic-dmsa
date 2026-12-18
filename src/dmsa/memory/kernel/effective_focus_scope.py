"""日期规则的对象核对。仅依据查询与当前行，不跨原件补人名或事项。"""

from __future__ import annotations

import re

_PERIOD = re.compile(r"([本这当上下前后同])(?:一)?([期季届轮批年月])")
_EN_PERIOD = re.compile(
    r"\b(this|current|next|following|last|previous)\s+"
    r"(term|round|year|month|season|batch|session|quarter|period)\b"
)
_DIRECTION = {
    "本": "current",
    "这": "current",
    "当": "current",
    "上": "previous",
    "前": "previous",
    "下": "next",
    "后": "next",
    "last": "previous",
    "this": "current",
    "following": "next",
}
_EN_AGENT = re.compile(r"\b([a-z][a-z'-]*)\s+(?:authori[sz]es?|permits?|allows?|appoints?)\b")
_EN_PRINCIPAL = re.compile(r"\b(?:for|by|on behalf of)\s+([a-z][a-z'-]*)\b")
_EN_PASSIVE = re.compile(r"\b(?:authori[sz]ed|permitted|appointed|allowed) by ([a-z][a-z'-]*)\b")
_EN_DUTY = re.compile(
    r"\bwho\s+(?:can|may|will|is (?:permitted|allowed|authori[sz]ed) to)\s+"
    r"(.+?)(?=\s+(?:for|on|at|by|from|as of|under|through|until)\b|[?.!,]|$)"
)
_ZH_DUTY = re.compile(
    r"(?:授权|委托|谁可以|谁有权)(?:给)?(?:谁|何人)?(?:来|去|负责|办理)?"
    r"([\u3400-\u9fff]{2,})(?=[ ,。?;!]|$)"
)
_EN_WORD = re.compile(r"[a-z][a-z'-]+")
_LINK = re.compile(r"(?:授权|委托)")


def _periods(text: str) -> dict[str, str]:
    return {
        unit: _DIRECTION.get(direction, direction)
        for pattern in (_PERIOD, _EN_PERIOD)
        for direction, unit in pattern.findall(text)
    }


def _stem(word: str) -> str:
    """比较动作词的常见变体，名词对象仍须匹配。"""
    if len(word) > 5 and word.endswith("ing"):
        return word[:-3]
    return word.removesuffix("s") if len(word) > 4 else word


def _english(request: str, text: str) -> bool:
    """有明确的授权关系时，同时对齐委托人和动作对象。"""
    duty = _EN_DUTY.search(request)
    agent = _EN_AGENT.search(text) or _EN_PASSIVE.search(text)
    if not duty or not (
        agent or re.search(r"\b(?:takes? over|authori[sz]ed|permitted|may|can)\b", text)
    ):
        return True
    principal = _EN_PRINCIPAL.search(request)
    owner = agent or _EN_PRINCIPAL.search(text)
    if principal and principal[1] not in {"the", "this", "that", "an"}:
        if owner and owner[1] != principal[1]:
            return False
        if not owner and principal[1] not in _EN_WORD.findall(text):
            return False
    return duty_terms(request) <= duty_terms(text, source=True)


def duty_terms(text: str, *, source: bool = False) -> frozenset[str]:
    """动作和对象使用同一词形，避免交接措辞额外加分。"""
    if not source:
        duty = _EN_DUTY.search(text)
        if not duty:
            return frozenset()
        text = duty[1]
    words = set(_EN_WORD.findall(text)) - {"the", "an", "to", "take", "over", "and"}
    return frozenset(_stem(w) for w in words)


def _chinese(request: str, text: str) -> bool:
    """授权对象可能插在动作前，不能把经办人的字面位置当作业务匹配。"""
    link = _LINK.search(request)
    if link and _LINK.search(text):
        prefix = request[: link.start()]
        principal = re.search(r"(?:获(?:得)?|由|受|经|被)([\u3400-\u9fff]{1,12})$", prefix)
        if not principal and request[link.end() :].startswith(("谁", "何人")):
            principal = re.search(r"(?:^|[ ,。!?])([\u3400-\u9fff]{1,8})$", prefix)
        if principal and not re.search(re.escape(principal[1]) + r"(?:授权|委托)", text):
            return False
    elif not re.search(r"谁可以|谁有权", request):
        return True
    task = _ZH_DUTY.search(request)
    if task and task[1] not in {"原句", "依据", "记录", "原文", "人员", "范围"}:
        return task[1].removesuffix("的是谁").removesuffix("的") in text
    return True


def _same_period_topic(request: str, text: str) -> bool:
    """期次本身不构成业务对象。出现明确期次时核对紧邻的主题。"""
    if match := _PERIOD.search(request):
        suffix = request[match.end() :].lstrip(" 的")
        if re.match(r"[\u3400-\u9fff]{2}", suffix) and suffix[:2] not in text:
            return False
    if match := _EN_PERIOD.search(request):
        before = _EN_WORD.findall(request[: match.start()])
        after = _EN_WORD.findall(request[match.end() :].removeprefix("'s"))
        ignored = {
            "the",
            "which",
            "what",
            "is",
            "are",
            "applies",
            "apply",
            "on",
            "for",
            "in",
            "of",
            "as",
            "at",
            "valid",
            "who",
            "to",
            "effective",
            "does",
            "do",
            "this",
            "current",
            "show",
            "me",
            "give",
            "please",
            "only",
            "tell",
            "list",
            "about",
            "record",
            "requested",
            "date",
            "applicable",
        }
        subjects = [w for w in before if w not in ignored]
        if not subjects and after and after[0] not in ignored:
            subjects = [after[0]]
        if subjects and _stem(subjects[0]) not in {_stem(w) for w in _EN_WORD.findall(text)}:
            return False
    return True


def compatible(request: str, text: str) -> bool:
    """明确期次或授权对象冲突时，日期再近也不能成为该业务的答案。"""
    scope = _periods(request)
    if any(unit in scope and scope[unit] != which for unit, which in _periods(text).items()):
        return False
    return _same_period_topic(request, text) and _english(request, text) and _chinese(request, text)
