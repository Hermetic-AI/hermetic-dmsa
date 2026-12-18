"""个人决策委托。把同一事项的授权、决定、撤权和保底约定按时间归并。"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from unicodedata import normalize

_AUTH = r"(?:授权|委托|委派|指定|任命|委任)"
_PICK = r"(?:决定|选定|选择|敲定|挑选|确定|拍板|定下)"
_RIGHT = r"(?:决定权|代理权|委托|授权|选择权|决策权|委任)"
_STOP = r"(?:撤权|撤销|撤回|收回|取消|终止|解除|作废|失效)"
_BACK = r"(?:默认|原定|保底|备用|备选)(?:方案|选择|安排|计划|值)?"
_ROLE = r"(?:mandate|authority|delegation|authorization|appointment|assignment|permission)"
_END = (
    r"(?:revok(?:e|ed)|revocation|withdraw(?:n|al)?|cancel(?:led|ed|lation)?|"
    r"rescind(?:ed)?|terminated?)"
)
_BASE = r"(?:fallback|default|backup|original)(?: plan| option| choice)?"
_ACT = r"(?:choose|select|decide(?: on)?|pick|settle|determine|finalize)"
_CN = r"[\w·-]{1,24}?"
_EN = r"[\w'-]+(?: [\w'-]+){0,3}?"
_TRIGGER = re.compile(
    rf"{_AUTH}|撤权|撤回|代理权|受托|\b(?:{_ROLE}|delegate|grant|revocation|authorized)\b"
)
_DECISION = re.compile(
    r"决定|决策|选择|选定|方案|敲定|结果|\b(?:decision|choice|selection|outcome|picked|chose)\b"
)


def intent(q: str) -> bool:
    """授权证明和受托选择必须同时有问询意图。"""
    return bool(
        _TRIGGER.search(q)
        and _DECISION.search(q)
        and re.search(
            r"我|撤权|\b(?:my|on my behalf|revocation|delegate)\b",
            re.sub(r"^我(?:要|想)(?=核对|查验|确认|查看)", "", q),
        )
        and not re.search(
            r"日期|截至|生效日|有效期|指定日|\d+[年月日]|\b(?:date|as of|effective)\b", q
        )
    )


def _topic(q: str) -> str:
    """抽取问句中的事项范围，保留项目修饰词。"""
    cn = re.search(
        r"(?:关于|针对|有关|查一下|给我|查询|请查|列出)([^,。?]+?)"
        r"(?:[,。?]|(?:的)?(?:最近|最新|最后|授权|委托))",
        q,
    )
    if cn:
        return cn[1].removesuffix("的")
    tail = re.search(r"(?:我(?:的)?|对于)([^,?。]+?)的(?:委托|决定|授权|受托|选择)", q)
    if tail:
        return tail[1]
    en = re.search(r"\b(?:for|regarding|about|on|concerning) (?:the )?(.+?)(?:,| and |[?.]|$)", q)
    return en[1] if en else ""


def _patterns(topic: str) -> list[re.Pattern[str]]:
    """组合授予动词、代理人、决策权、事项及代表关系。"""
    item = re.escape(topic)
    noun = rf"(?:the |my )?{item}"
    person = rf"(?P<actor>{_CN})"
    name = rf"(?P<actor>{_EN})"
    return [
        re.compile(pattern)
        for pattern in (
            rf"我(?:本人)?(?:只|仅|已|全权|正式|重新)*{_AUTH}(?:给)?{person}"
            rf"(?:一人|独自|全权|代我|替我|为我|代表我|来)*{_PICK}{item}",
            rf"{item}(?:的决定权)?由我(?:全权|只|仅)?{_AUTH}{person}(?:一人|独自)?{_PICK}",
            rf"(?:能|可|可以|有权)(?:替我|代我|代表我){_PICK}{item}的(?:人)?(?:只有|是){person}",
            rf"我{_AUTH}{person}(?:为|担任){item}的(?:唯一|全权)?(?:决策人|决定人|代理人|负责人)",
            rf"(?:仅|只有|只)?{person}(?:有权|可以|能|获准)(?:代表我|替我|代我){_PICK}{item}",
            r"i (?:only |hereby |now |again )*"
            r"(?:authori[sz]e|appoint|allow|trust|designate|permit) "
            rf"(?:only )?{name}(?: alone)? to {_ACT} {noun}(?: for me| on my behalf)?",
            rf"(?:the |my )?(?:sole |only |exclusive )?"
            rf"(?:delegate|representative|decision maker)"
            rf"(?: i (?:appoint|chose|designate))? for {noun} is {name}",
            rf"(?:only )?{name}(?: alone)? (?:may|can|has my permission to) {_ACT} {noun}"
            rf"(?: on my behalf| for me)",
            rf"(?:only )?{name}(?: alone)? has my (?:permission|authority) to {_ACT} {noun}",
            rf"i (?:give|grant) {name} (?:exclusive |sole |full )?"
            rf"(?:authority|permission|power|control)"
            rf" (?:over |to {_ACT} ){noun}",
            rf"i delegate (?:the )?(?:choice of |decision on )?{noun} to {name}",
        )
    ]


def _restores(text: str) -> bool:
    """恢复必须明确关联撤权条件和保底选项。"""
    if re.search(r"不恢复|不自动|不再|不可|不会|不得|\b(?:not|never|no)\b", text):
        return False
    return bool(
        re.search(
            rf"{_STOP}.{{0,12}}(?:恢复|回到|启用|改回|沿用|回退).{{0,5}}{_BACK}|"
            rf"\b{_END}\b.{{0,32}}\b(?:restore|reinstate|resume|revert|reactivate)s?\b.{{0,12}}\b{_BASE}\b",
            text,
        )
    )


def _withdrawn(text: str, item: str, actor: str) -> bool:
    """只关闭涉及当前受托人和该事项的授权，忽略别的委托。"""
    name = re.escape(actor)
    person = rf"(?:我(?:已|现)?)?(?:{_STOP})了?(?:给|对)?{name}"
    return bool(
        re.fullmatch(
            rf"{person}(?:对|的){item}(?:的)?{_RIGHT}|"
            rf"{name}的{item}(?:的)?{_RIGHT}(?:现已|已|被)?{_STOP}|"
            rf"{item}的{_RIGHT}(?:到此|已)?{_STOP},\s*{name}的(?:决定|选择){_STOP}|"
            rf"(?:我)?{_STOP}了?(?:对|给)?{name}(?:的)?(?:{_AUTH}|{_RIGHT})(?:来|去)?{_PICK}{item}|"
            rf"i {_END} (?:my |the )?(?:{item} {_ROLE} (?:given to|of|for|to) {name}|"
            rf"{_ROLE} (?:given to|to|of|for) {name} (?:for|on|over) (?:the )?{item}|"
            rf"{name}'s {_ROLE} (?:for|over|to {_ACT}) (?:the )?{item})|"
            rf"{name} (?:has lost|lost|is relieved of) (?:the )?"
            rf"(?:{_ROLE} i gave for (?:the )?{item}|{item} {_ROLE})(?: with immediate effect)?",
            text,
        )
    )


def _choice(text: str, item: str, actor: str) -> bool:
    """核对决策人和选择对象。建议、示例及提议不是已作出的选择。"""
    name = re.escape(actor)
    return bool(
        re.fullmatch(
            rf"{name}(?:已|最终)?{_PICK}(?:了|的)?{item}(?:用|采用|为|是|选|选用|定为).+|"
            rf"{name}(?:已|最终)?{_PICK}(.+)(?:作为|用于){item}|"
            rf"{name}(?:为|给){item}(?:最终)?{_PICK}(?:了)?.+|"
            rf"{name} (?:has )?(?:selected|chose|chosen|picked|settled on|decided on) .+ "
            rf"(?:for|as) (?:the |my )?{item}|"
            rf"{name}'s (?:choice|decision|selection) for (?:the )?{item} (?:is|was) .+",
            text,
        )
    )


@dataclass
class _State:
    """每次新委托都开始一个独立的决定周期。"""

    actor: str = ""
    grant: str = ""
    repeal: str = ""
    selected: str = ""
    fallback: str = ""
    restore: bool = False


def select(q: str, rows: Mapping[str, str]) -> tuple[str, ...] | None:
    """返回授权和同一受托人的决定，或撤回和有依据的保底原件。"""
    topic = _topic(q)
    if not topic or len(topic) > 100:
        return None
    item = re.escape(topic)
    patterns = _patterns(topic)
    default = re.compile(
        rf"(?:我的)?{_BACK}(?:是|为|:){item}(?:用|为|是|采用|选用).+|"
        rf"{item}的(?:我的)?{_BACK}(?:是|为|:).+|"
        rf"my {_BASE} for (?:the )?{item} (?:is|was) .+"
    )
    state = _State()
    for key, raw in rows.items():
        if "\n" in raw or re.search(r"[?？]", raw):
            continue
        text = " ".join(normalize("NFKC", raw).casefold().replace("’", "'").split()).strip(" .。")
        if topic not in text:
            continue
        head = re.split(r"[,;。]|\.\s", text, maxsplit=1)[0]
        if default.fullmatch(head):
            state.fallback = key
            continue
        grant = next((m for pattern in patterns if (m := pattern.fullmatch(head))), None)
        if grant and re.search(r"\b(?:not|never|neither|nobody|no)\b|不再|并非|没有|并未", head):
            return ()
        if grant:
            state = _State(
                actor=grant["actor"], grant=key, fallback=state.fallback, restore=_restores(text)
            )
        elif state.actor and (
            _withdrawn(head, item, state.actor) or _withdrawn(text, item, state.actor)
        ):
            state.repeal = key
            state.restore = (state.restore or _restores(text)) and not re.search(
                r"不(?:再|自动)?恢复|不启用|\b(?:not|never) (?:restore|reinstate|resume)", text
            )
        elif state.actor and not state.repeal and _choice(head, item, state.actor):
            state.selected = key
    if state.actor:
        person = re.search(
            r"\b(?:to|by) ([\w'-]+)(?:'s)? (?:and|for)|(?:授予|委托给)([\w·]+?)(?:的|来)", q
        )
        if person and (person[1] or person[2]) != state.actor:
            return ()
    if state.repeal:
        return (state.repeal, state.fallback) if state.restore and state.fallback else ()
    if state.grant and state.selected:
        return state.grant, state.selected
    return ()
