"""解析带独立主体的登记查阅，在可见前缀内隔离排除说明与正面记录。"""

import re
from collections.abc import Mapping

from dmsa.memory.kernel.revision_focus_sequence import sequence

_SUFFIX = re.compile(
    r"[。？,，](?:只|仅)(?:引|取|看|要|引用)(?:最新|最终|相关|对应)(?:定案|登记|记录|决定)$"
    r"|[.?]\s*(?:just )?(?:cite|send|include|quote|show) (?:only )?(?:the )?"
    r"(?:latest|relevant|matching|final) (?:choice|entry|record|decision)$"
)
_HISTORY = (
    r"(?:回看|查阅|查询|核对)(.+?)在(?:指定|所选|请求)版本(?:是否|有没有)登记了?(.+)",
    r"(?:check|find|review) (?:the )?(?:requested|selected|specified) "
    r"(?:revision|version) of (.+?) for (.+)",
    r"(.+?)[，,](?:只|仅)?(?:取|查|看)第\d+次(?:登记|记录)时(.+?)的(?:有效)?记录",
    r"for (.+?), (?:quote|show|find) (?:only )?(?:the )?(?:entry|record) "
    r"(?:in force )?at (?:revision|version) \d+ (?:about|for) (.+)",
)
_ZH_CHECK = re.compile(r"(?:请|帮我|请帮我)?(?:核实|核对|查询|确认)(.+?)的(.+)")
_EN_CHECK = re.compile(r"(?:please )?(?:check|verify|find|confirm) (.+) for (.+)")
_NEGATIVE = re.compile(
    r"不涉及|不含|不包括|不涵盖|未登记|尚未记录|未记录|没有登记|排除|"
    r"\b(?:exclud(?:ing|es|ed)|not (?:covered|included|recorded|registered)|"
    r"does not (?:include|cover)|no (?:record|entry|registration))\b"
)


def _clean(text: str) -> str:
    """去除冠词但保留实体和属性的其他限定词。"""
    return re.sub(r"^(?:the|our) ", "", text.strip())


def parse(query: str) -> tuple[str, str, bool] | None:
    """提取独立主体与待查字段，第三项表示只查正式登记。"""
    text = query.casefold().strip().rstrip("。.?？")
    core = _SUFFIX.sub("", text)
    for i, pattern in enumerate(_HISTORY):
        if match := re.fullmatch(pattern, core):
            return _clean(match[1]), _clean(match[2]), i < 2
    if core != text and (pair := re.fullmatch(r"([^。.，,]+)(?:。|\. )(.+)", core)):
        return _clean(pair[1]), _clean(pair[2]), True
    if match := _ZH_CHECK.fullmatch(core):
        return match[1], match[2], False
    if match := _EN_CHECK.fullmatch(core):
        return _clean(match[2]), _clean(match[1]), False
    return None


# 仅用于在动作问句与登记的职责名之间建立对应，不能跨主体选取记录。
_ROLES = (
    r"摄影师?|拍照|拍摄|拍片|谁拍|photograph\w*",
    r"放映员?|投影师?|放片|projectionist",
    r"主持|司仪|主持人",
    r"(?:领奖|颁奖)(?:地址|地点)?|奖.*领",
    r"\b(?:sound engineer|audio engineer|mixing desk|sound board)\b",
    r"\b(?:locksmith|cut\w* .*keys?)\b",
    r"\b(?:florist|flowers?|floral)\b",
    r"\b(?:referee|officiat\w*|umpire)\b",
)


def _aligned(ask: str, field: str) -> bool:
    """裸属性须相同，动作问句可通过职责或中心名词核对。"""
    if ask == field:
        return True
    if not re.search(r"谁|什么|哪里|哪位|^(?:who|where|what)\b", ask):
        return False
    if any(re.search(role, ask) and re.fullmatch(role, field) for role in _ROLES):
        return True
    if noun := re.search(r"什么([\u3400-\u9fff]{2,})$", ask):
        return field in {noun[1], noun[1] + "花色", noun[1] + "颜色", noun[1] + "款式"}
    words = re.findall("[a-z]+", ask)
    return len(field.split()) >= 2 and all(w in words or w + "s" in words for w in field.split())


def _field(owner: str, text: str) -> str | None:
    """只承认完整登记谓语与完整主体，不能把清单里提及的名字当答案。"""
    name = re.escape(owner)
    for pattern in (
        rf"{name}(?:已|正式)?(?:登记|记录|注册)的(.+?)(?:是|为|：).+",
        rf"{name}的(.+?)(?:已)?(?:登记|记录)为.+",
        rf"(?:we|i) (?:recorded|registered|listed) .+? as (.+?) for (?:the )?{name}",
        rf"(?:the )?(.+?) for (?:the )?{name} (?:was|is) (?:registered|recorded) as .+",
    ):
        if found := re.fullmatch(pattern, text):
            return _clean(found[1])
    return None


def registered(
    intent: tuple[str, str, bool], rows: Mapping[str, str], unsafe: re.Pattern[str]
) -> tuple[str, ...] | None:
    """排除说明永不交付。无唯一登记或存在未决修订时不按顺序猜测。"""
    owner, ask, strict = intent
    if not owner or not ask or re.search(r"[\n,，。;；]", owner + ask):
        return None
    hits: list[str] = []
    excluded = False
    clauses: list[tuple[str, str]] = []
    scope = re.compile(rf"^(?:for (?:the )?)?{re.escape(owner)}[,，]\s*(.+)$")
    for key, raw in rows.items():
        text = raw.casefold().strip().rstrip(".。")
        if owner not in text or (
            owner.isascii() and not re.search(rf"(?<!\w){re.escape(owner)}(?!\w)", text)
        ):
            continue
        if len(raw) > 360 or "\n" in raw:
            return None
        if negative := _NEGATIVE.search(text):
            target = _clean(text[negative.end() :].strip(" ，,:："))
            if ask in text or (target and _aligned(ask, target)):
                excluded = True
            continue
        field = _field(owner, text)
        clause = scope.fullmatch(text)
        if field or clause:
            if unsafe.search(text) or re.search(r"[。;；!?！？]|\.\s|\d{4}[-年]", text):
                return None
            if field and _aligned(ask, field):
                hits.append(key)
            elif clause:
                clauses.append((key, clause[1]))
        elif ask in text and unsafe.search(text):
            return None
    if hits:
        return tuple(hits) if len(hits) == 1 and not clauses else None
    if not strict and clauses:
        return sequence(ask, clauses)
    return () if excluded else None
