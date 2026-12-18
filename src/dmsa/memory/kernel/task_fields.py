"""把明确的项目通知拆成带原句位置的字段。"""

import re
from dataclasses import dataclass

_CHANGE = r"改成|改为|调整为|更正为|变更为|改到"
_DAY = re.compile(
    rf"(?:发布日(?:期)?|上线日(?:期)?|发布|上线)?(?P<op>{_CHANGE}|是|为|定在|在)?"
    r"(?P<day>(?:每?周|星期)[一二三四五六日天])(?:发布|上线)?"
)
_RULE = re.compile(
    rf"(?:发布前|上线前|前提|要求)?(?P<op>{_CHANGE})?(?:必须|需要|须)(?:先)?"
    r"(?P<rule>[\w-]{1,48})"
)
_FIELD = re.compile(rf"([\w-]{{1,20}}?)({_CHANGE}|=|：|:)([^，,。；;\n]{{1,80}})")
_ALIASES = {
    "发布日": "日期",
    "发布日期": "日期",
    "上线日": "日期",
    "上线日期": "日期",
    "前提": "要求",
    "发布前提": "要求",
}
_UNSAFE = re.compile(
    r"仅限|只有|除非|如果|暂定|可能|建议|取消|撤[销回]|不再|尚未|作废|过期|待定|失效|[?？]"
)


@dataclass(frozen=True)
class Fact:
    """一个字段的原文证据，区间相对来源切片，左闭右开。"""

    field: str
    value: str
    change: bool
    source: str
    quote: str
    start: int


def _parse(text: str) -> tuple[str, str, bool] | None:
    if _UNSAFE.search(text):
        return None
    if m := _DAY.fullmatch(text):
        return "日期", m["day"], bool(re.fullmatch(_CHANGE, m["op"] or ""))
    if m := _RULE.fullmatch(text):
        return "要求", m["rule"], bool(m["op"])
    if m := _FIELD.fullmatch(text):
        key = _ALIASES.get(m[1], m[1])
        value = m[3].strip()
        if not value or key in ("发布安排", "上线安排"):
            return None
        return key, value, bool(re.fullmatch(_CHANGE, m[2]))
    return None


def events(subject: str, source: str, text: str, offset: int) -> list[Fact] | None:
    """不跳过同一事项里无法解释的后续条款，避免旧值复活。"""
    line = text.strip()
    tail = line[len(subject) + offset :].lstrip()
    offset = len(line) - len(subject) - len(tail)
    line = subject + tail
    head = re.match(re.escape(subject) + r"(?:的)?(?:发布安排[：:]|上线安排[：:]|[：:])?", line)
    if not head:
        return None
    result: list[Fact] = []
    for match in re.finditer(r"[^，,。；;\n]+", line[head.end() :]):
        raw = match[0].strip()
        if not raw or raw in ("其他要求不变", "其余不变", "其他不变"):
            continue
        parsed = _parse(raw)
        if not parsed:
            return None
        field, value, change = parsed
        result.append(
            Fact(
                field,
                value,
                change,
                source,
                raw,
                len(text)
                - len(text.lstrip())
                + offset
                + head.end()
                + match.start()
                + match[0].index(raw),
            )
        )
    return result or None
