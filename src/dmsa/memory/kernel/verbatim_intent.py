"""区分原文交付格式与业务条件，保留不能归类的限定词。"""

from __future__ import annotations

import re
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass

_SUFFIX = re.compile(
    r"(?<=[.?。？])\s*(?:(?:give\s+)?only\s+(?:that|the|their)\b|"
    r"(?:leave|return|empty)\s+(?:empty|nothing|if)\b|(?:只|仅)(?:给|取|列))"
    r"|[,，]\s*(?:or nothing\b|(?:无|没|缺)[^，。]{0,12}留空)",
    re.I,
)
_BOUNDARY = re.compile(r"(?<=[。！？!?])\s*|(?<=\.)\s+")
_EMPTY = re.compile(
    r"(?:(?:请|若|如果)?(?:证据不全|材料不全|材料不齐|证据不齐|缺证|"
    r"任何一条缺失|无法确认所有条目|缺一条|缺少任何依据|缺少依据|依据不足|"
    r"没有证据|证据不足)"
    r"(?:时|就|则)?(?:请|全部)?(?:留空|留白|返回空|不回复|不返回(?:内容)?|"
    r"提交空(?:结果)?|空)|"
    r"(?:otherwise )?(?:do not|don't) answer|"
    r"(?:否则|不然)(?:请)?(?:不作答|不回复|不回答)|"
    r"leave empty without complete evidence|"
    r"(?:please )?(?:leave (?:it )?blank|(?:send|return|give) (?:nothing|blank)|stay silent) "
    r"if (?:(?:any |the |a required )?(?:"
    r"one(?: is)?|evidence|sources?|support|documents?|records?) (?:is |are )?)?"
    r"(?:incomplete|missing|unavailable|absent))",
    re.I,
)
# 先认出全文要求，再检查每个词。遇到日期、人群、否定或未知成分时不截断。
_LITERAL = re.compile(
    r"逐字|照抄|照录|抄全|抄录|复制|全文|完整原文|完整原句|原字原句|原样|"
    r"\b(?:verbatim|word for word|in full|exactly|unchanged|entire|complete)\b",
    re.I,
)
_PRESERVE = re.compile(
    r"保留.{0,40}(?:限制|条件|标点)|(?:限制|条件|标点).{0,40}(?:不能省|不删|原样)|"
    r"keep.{0,40}(?:limits?|restrictions?|conditions?|punctuation|mark)|"
    r"preserve.{0,40}(?:limits?|restrictions?|conditions?|punctuation|mark)|"
    r"(?:with|including).{0,40}(?:limits?|restrictions?|conditions?).{0,40}"
    r"(?:final|end|closing).{0,12}(?:mark|punctuation)",
    re.I,
)
_ZH = re.compile(
    r"若|别概括|符号|附带|需要|依据|抄全|不能省略|不能省|最后一个|最后|"
    r"我|核对|原件|要|存档|请勿删|或|时|请核账|把|将|复制|记录|按|句尾|都保留|我要存档|为了|归档|抄|句末标点|如果|否则|不作答|证据齐全|为了?存档|请|务必|只交|仅交|所需|必要|所有|每条|每一条|各条|全部|逐条|"
    r"消息|条目|材料|原件|的|完整|原文|原字原句|全文|逐字|原样|照录|照抄|抄录|引用|给出|"
    r"保留|带上|一并|含|包括|包含|不能省略|限制|条件|标点|末尾|句末|最后一个|原句|都|要|也|给|到|和|及|与|、|，|,|\s"
)
_EN = frozenset(
    (
        "for",
        "audit",
        "of",
        "to",
        "whole",
        "need",
        "i",
        "file",
        "from",
        "wording",
        "item",
        "items",
        "filing",
        "please",
        "give",
        "send",
        "return",
        "quote",
        "copy",
        "cite",
        "reproduce",
        "show",
        "include",
        "included",
        "keep",
        "preserve",
        "preserving",
        "closing",
        "mark",
        "restriction",
        "through",
        "its",
        "keeping",
        "retaining",
        "start",
        "finish",
        "otherwise",
        "do",
        "not",
        "answer",
        "missing",
        "if",
        "any",
        "a",
        "an",
        "blank",
        "nothing",
        "empty",
        "without",
        "leave",
        "stay",
        "silent",
        "evidence",
        "all",
        "each",
        "every",
        "required",
        "necessary",
        "original",
        "relevant",
        "full",
        "complete",
        "entire",
        "records",
        "record",
        "entries",
        "entry",
        "message",
        "messages",
        "documents",
        "document",
        "text",
        "sources",
        "source",
        "evidence",
        "word",
        "verbatim",
        "exactly",
        "sentences",
        "reproduce",
        "copy",
        "paste",
        "both",
        "notices",
        "conditions",
        "source",
        "required",
        "one",
        "is",
        "are",
        "incomplete",
        "full",
        "quote",
        "each",
        "if",
        "present",
        "unchanged",
        "in",
        "with",
        "the",
        "a",
        "and",
        "including",
        "restrictions",
        "limits",
        "condition",
        "conditions",
        "end",
        "final",
        "punctuation",
        "as",
        "written",
    )
)


def _format(text: str) -> bool:
    """只认可不带业务实体的独立格式句。"""
    if re.fullmatch(
        r"两(?:份|条|项)都要，保留各自(?:限制|条件)|"
        r"return both notices, retaining each restriction",
        text,
        re.I,
    ):
        return True
    if re.fullmatch(r"(?:请)?(?:勿删|不要删除)(?:限制|条件)(?:或|和)(?:句末|末尾)标点", text):
        return True
    text = re.sub(
        r"^(?:after applying the requested scope, |i need (?:the )?)", "", text, flags=re.I
    )
    text = re.sub(r", no paraphrase(?=,|$)", "", text, flags=re.I)
    if not (_LITERAL.search(text) or _PRESERVE.search(text)):
        return False
    if re.search("[一-鿿]", text):
        return _ZH.sub("", text) == ""
    return bool(
        re.fullmatch(r"[a-zA-Z ,]+", text)
        and set(text.lower().replace(",", " ").split()) <= _EN
        and re.search(
            r"\b(?:quote|copy|cite|reproduce|send|give|return|show|include|paste|keep|"
            r"complete original text)\b",
            text,
            re.I,
        )
    )


@dataclass(frozen=True)
class RequestIntent:
    """一次请求的业务问题与交付义务，保留原句供审计。"""

    original: str
    business: str
    literal: bool
    require_complete: bool


_ACTIVE: ContextVar[RequestIntent | None] = ContextVar("request_intent", default=None)


def parse_request(query: str) -> RequestIntent:
    """只移除可独立识别的格式句，业务条件和问题按原顺序保留。"""
    if len(query) > 512:
        return RequestIntent(query, query, False, False)
    ends = [m.end() for m in _BOUNDARY.finditer(query) if m.end() < len(query)]
    parts = [query[i:j] for i, j in zip([0, *ends], [*ends, len(query)], strict=True)]
    kept: list[str] = []
    literal = False
    complete = False
    for part in parts:
        text = part.strip().rstrip("。.!！").strip()
        if re.fullmatch(r"我要核对原件|i need to check the original", text, re.I):
            literal = True
            continue
        head, sep, tail = text.rpartition("，")
        if sep and _EMPTY.fullmatch(tail) and _format(head):
            text = head
            complete = True
        if _format(text):
            literal = True
            complete = complete or bool(_EMPTY.search(text))
        elif _EMPTY.fullmatch(text):
            complete = True
        else:
            kept.append(part)
    if not literal and not (complete and re.search(r"[?？]", query)):
        return RequestIntent(query, query, False, complete)
    business = "".join(kept).strip()
    return RequestIntent(query, business or query, literal, complete)


@contextmanager
def request_scope(query: str) -> Iterator[RequestIntent]:
    """同一 Search 中的筛选、组合和交付使用同一份解析。"""
    parsed = parse_request(query)
    token = _ACTIVE.set(parsed)
    try:
        yield parsed
    finally:
        _ACTIVE.reset(token)


def active_intent() -> RequestIntent | None:
    """返回当前请求的已解析意图。"""
    return _ACTIVE.get()


def without_suffix(core: str) -> str:
    """疑问句后仍有业务内容时不可在中途截断。"""
    suffix = _SUFFIX.search(core)
    if suffix and not re.search(r"[。？?!]|\.\s", core[suffix.end() :].rstrip("。？?!")):
        core = core[: suffix.start()]
    return core


def complete_required(query: str) -> bool:
    """格式句清理后仍能查到同一次请求的完整证据义务。"""
    active = _ACTIVE.get()
    if active is not None and query in (active.original, active.business):
        return active.require_complete
    return parse_request(query).require_complete


def clean_query(query: str) -> str:
    """移除可识别的格式句，同时保留业务问题、条件及原始顺序。"""
    active = _ACTIVE.get()
    if active is not None and query in (active.original, active.business):
        return active.business
    return parse_request(query).business
