"""识别同一事项明确要求成对交付的原件，缺项和冲突均不返回单条。"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass

from dmsa.memory.kernel import quote_record_pair

_PRIMARY = r"公告|通告|通知|告示|\b(?:notice|announcement|bulletin)\b"
_EXTRA = (
    r"补充(?:条款|规定|说明|细则|通知)|附加条款|补遗|"
    r"\b(?:addendum|supplement|supplementary terms|additional terms)\b"
)
_PAIR = re.compile(
    r"(?:两|二|2)(?:项|份|条|个)(?:的)?(?:确认|凭据|凭证|证明|核准)|"
    r"\b(?:both|two|2) (?:confirmations|receipts|proofs|certificates|approvals)\b"
)
_BOTH = re.compile(
    r"交齐|单项不收|缺一不可|一起|同时|都要|均需|一并|和|与|及|、|&|两项|两份|两条|"
    r"\b(?:and|both|together|neither|plus|pair|two|along with)\b"
)
_SINGLE = re.compile(
    r"不要|不需|不用|无须|任选|只要|仅需|任选其一|二选一|或是|或者|"
    r"\b(?:either|optional|without|excluding|instead|only one|not both|do not|don't)\b|"
    r"\bor (?!neither\b)"
)
_INVALID = re.compile(
    r"撤回|撤销|失效|作废|废止|取消|撤消|收回|未确认|未确定|不确定|暂定|待定|待确认|"
    r"不再有效|撤掉|未批准|请忽略|尚待|已废弃|已被替代|草稿|草案|拟定|传闻|据说|转述|听说|另行通知|更正|替换|尚未|…|\.{3}|"
    r"\b(?:revok\w*|withdraw\w*|withdrew|cancel\w*|supersed\w*|rescind\w*|void|"
    r"pending|unconfirmed|unknown|draft|tentative|provisional|rumou?r|reportedly|"
    r"invalid|obsolete|disregard|expired|tbd|no longer|retract\w*|replaced|"
    r"not (?:yet )?(?:confirmed|approved|valid(?! for )|final))\b"
)
_BOUNDARY = r"[,，:：。；;!?！？]|\.(?=\s|$)"
_UNCLEAR = re.compile(
    r"或者|以及|、|上述|这个|那个|之前|截至|最新|生效|历史|"
    r"\b(?:and|or|those|this|that|latest|previous|as of|effective|before|after)\b"
)


@dataclass(frozen=True)
class Group:
    """明确的事务名称和两种不同的原件角色。"""

    subject: str
    notice: str = ""
    extra: str = ""
    limits: bool = False
    labels: tuple[str, ...] = ()


def _labels(request: str) -> tuple[str, ...]:
    """对明确并列的字段名逐一核实，防止用同一事项的相邻字段凑数。"""
    question = re.split(r"[?？。.!！]", request, maxsplit=1)[0]
    en = re.fullmatch(
        r"(?:what are|confirm|give|list|show) (?:the )?([\w-]+(?: [\w-]+){0,2})"
        r" and (?:the )?([\w-]+(?: [\w-]+){0,2})",
        question,
    )
    zh = re.fullmatch(
        r"(?:请)?(?:确认|列出|给出|提供)?([\w-]{2,8})[和与及、]([\w-]{2,8}?)(?:分别)?(?:是什么|是哪些|有哪些)?",
        question,
    )
    if direct := en or zh:
        return direct.groups()
    return ()


def parse(query: str) -> Group | None:
    """先找独立的事项前缀，再辨认两份原件或两项确认。"""
    if len(query) > 512:
        return None
    if fields := quote_record_pair.labels(query):
        return Group("", labels=fields)
    if topics := _topics(query):
        return Group("", limits=True, labels=topics)
    pieces = re.split(_BOUNDARY, query, maxsplit=1)
    if len(pieces) != 2:
        return None
    head, request = (p.strip() for p in pieces)
    subject = re.sub(r"^(?:请查(?:询)?|关于|针对|(?:for|regarding|about) )", "", head)
    if not re.fullmatch(r"[\w·'’&-]+(?: [\w·'’&-]+){0,8}", subject) or len(subject) < 2:
        return None
    if (
        _UNCLEAR.search(subject)
        or re.search(r"截至|生效日|历史版本|\bas of\b|\beffective (?:on|from)\b", request)
        or _SINGLE.search(request)
        or not _BOTH.search(request)
    ):
        return None
    additions = re.findall(_EXTRA, request)
    notices = re.findall(_PRIMARY, re.sub(_EXTRA, "", request))
    if _PAIR.search(request):
        return Group(subject, labels=_labels(request)) if not (additions or notices) else None
    if len(notices) != 1 or len(additions) != 1:
        return None
    if not re.search(
        rf"(?:{_PRIMARY})\s*(?:和|与|及|、|[,+，]|and|plus|&|along with)\s*(?:(?:the|its) )?"
        rf"(?:{_EXTRA})|(?:{_EXTRA})\s*(?:和|与|及|、|and|plus)\s*(?:the )?(?:{_PRIMARY})",
        request,
    ):
        return None
    limits = bool(re.search(r"限制|限定|条件|\b(?:restrictions?|limits?|conditions?)\b", request))
    return Group(subject, notices[0], additions[0], limits)


def _document(group: Group, line: str) -> str | None:
    """角色须紧贴完整事项，正文须有内容，显式索取的限制不得缺失。"""
    match = re.fullmatch(
        rf"{re.escape(group.subject)}(?:的| |'s |’s )?"
        rf"({re.escape(group.notice)}|{re.escape(group.extra)})"
        r"\s*[。.,，:：]\s*(.+)",
        line,
    )
    if not match:
        return None
    body = match[2]
    if (
        not re.search(r"\w", body)
        or _INVALID.search(body)
        or not body.endswith((".", "。", "!", "！"))
    ):
        return None
    if group.limits and not re.search(
        r"[\w)]\s*[；;。.!！]\s*\w|只限|仅|不得|须|除外|限制|"
        r"\b(?:only|unless|except|must|restricted|limited|before|after|per)\b",
        body,
    ):
        return None
    return match[1]


def _confirmation(subject: str, line: str) -> tuple[str, bool] | None:
    """从局部字段与断言抽取确认项，另行确认的字段可放在事项前后。"""
    name = re.escape(subject)
    if re.search(r"[\u4e00-\u9fff]", subject):
        match = re.fullmatch(
            rf"{name}(?P<flag>(?:另(?:有|行)?|补充|再次)?(?:确认|核准))?\s*[,，:：]\s*"
            r"(?P<field>[\w·-]{1,30}?)(?P<verb>已?确定为|已?确认为|已?核定为|定为|是|为)"
            r"(?P<value>[^。！？,，；;]+)[。.]?",
            line,
        )
    else:
        item = r"(?P<field>[\w'-]+(?: [\w'-]+){0,6})"
        value = (
            r" (?:is|are) (?P<flag>(?:confirmed|approved|set|fixed) (?:as|for|at|to be) )?"
            r"(?P<value>[^.!?;]+)\.?"
        )
        match = re.fullmatch(rf"for {name},? the {item}{value}", line)
        if not match:
            match = re.fullmatch(rf"(?:the )?{item} for {name}{value}", line)
    if (
        not match
        or not re.search(r"\w", match["value"])
        or re.match(
            r"不|未|待|无效|(?:not|no|none|possibly|probably|yet to be|to be confirmed)\b",
            match["value"],
        )
    ):
        return None
    confirmed = bool(match["flag"] or match.groupdict().get("verb") not in (None, "是", "为"))
    field = re.sub(r"^(?:the |已确认的)|已$", "", match["field"])
    return field, confirmed


def select(group: Group, rows: Mapping[str, str]) -> tuple[str, ...]:
    """每个必需角色只允许一个原件。已识别的缺组明确判空，避免排序补位。"""
    if not group.subject and group.labels:
        if not group.limits:
            if any(_INVALID.search(line) for line in rows.values()):
                return ()
            return quote_record_pair.select(group.labels, rows)
        return _paired(group.labels, rows)
    subject = re.escape(group.subject)
    if group.subject.isascii():
        subject = rf"(?<![\w-]){subject}(?![\w-])"
    by_role: dict[str, str] = {}
    confirmed = False
    for key, line in rows.items():
        if not re.search(subject, line):
            continue
        if _INVALID.search(line) or re.search(r"[?？]", line):
            return ()
        if group.notice:
            role = _document(group, line)
        else:
            field = _confirmation(group.subject, line)
            role = field[0] if field else None
            if field and field[1]:
                confirmed = True
        if role is None:
            if group.notice and re.match(
                rf"{subject}(?:的| |'s |’s )?"
                rf"(?:{re.escape(group.notice)}|{re.escape(group.extra)})",
                line,
            ):
                return ()
            if not group.notice and re.search(r"确认|确定为|\bconfirmed\b", line):
                return ()
            continue
        if role in by_role:
            return ()
        by_role[role] = key
    if len(by_role) != 2:
        return ()
    if group.notice:
        return by_role[group.notice], by_role[group.extra]
    if group.labels and set(group.labels) != set(by_role):
        return ()
    return tuple(by_role.values()) if confirmed else ()


def _topics(query: str) -> tuple[str, ...]:
    """仅识别两个独立主题且明确需要两份原文的请求。"""
    zh = re.fullmatch(
        r"(?:请)?(?:归档|同时引用|引用|照录|复制|提供)([一-鿿]{2,8})[和与及]([一-鿿]{2,8})"
        r"两条(?:告示|公告|通知)(?:，(?:附带条件都要|条件不可省略|保留各自限制))?"
        r"(?:。\s*两条都要，保留各自限制)?。?",
        query,
    )
    en = re.fullmatch(
        r"(?:copy|quote|give) both notices in full, including the ([a-z-]+) and "
        r"([a-z-]+) conditions"
        r"(?:\. return both notices, retaining each restriction)?\.?",
        query,
    )
    named = re.fullmatch(
        r"(?:请)?(?:把|提供|照录|复制)([一-鿿]{2,10})(?:公告|通知)[和与及]"
        r"([一-鿿]{2,10})补充(?:条款|通知)?(?:都)?全文(?:照录|发来|复制)"
        r"(?:，保留两项限制)?(?:。\s*两条都要，保留各自限制)?。?",
        query,
    )
    parallel = re.fullmatch(
        r"(?:copy|quote|give) the ([a-z-]+) and ([a-z-]+) notices with "
        r"(?:both|their) (?:restrictions|conditions)"
        r"(?:\. return both notices, retaining each restriction)?\.?",
        query,
    )
    main = re.fullmatch(
        r"(?:我需要|请提供)主([一-鿿]{2,8})(?:通知|公告)[和与及]([一-鿿]{2,8})"
        r"说明的完整原文及各自限制。?",
        query,
    )
    match = zh or en or named or parallel or main
    if not match or _SINGLE.search(query) or _UNCLEAR.search(query.replace(" and ", " ")):
        return ()
    return match[1], match[2]


def _paired(labels: tuple[str, ...], rows: Mapping[str, str]) -> tuple[str, ...]:
    """仅在可见原件唯一成对时按正文匹配，两项须分别有独立限制。"""
    if len(rows) != 2 or labels[0] == labels[1]:
        return ()
    roles: dict[str, str] = {}
    owner = ""
    for key, text in rows.items():
        match = re.fullmatch(
            r"([一-鿿]{2,24}|[a-z'-]+(?: [a-z'-]+){0,6}) ?"
            r"(公告|通知|告示|补充|notice|addendum|补充条款|supplement)[，。.:：] *"
            r"([^;；。!?？]+)[;；] *([^;；。!?？]+)[。.]",
            text,
        )
        if (
            not match
            or _INVALID.search(text.replace("另备替换", "另备"))
            or (owner and match[1] != owner)
        ):
            return ()
        owner, role, body, limit = match.groups()
        if not re.search(
            r"必须|须|最多|最少|只能|仅|禁止|不得|每人|限|时出示|前[^，。]{1,10}封闭|"
            r"\b(?:must|only|keep|per|required|before|after|not offered|leave)\b",
            limit,
        ):
            return ()
        primary = role in {"公告", "通知", "告示", "notice"}
        if not quote_record_pair.covers(labels[0 if primary else 1], body):
            return ()
        roles["main" if primary else "extra"] = key
    return (roles["main"], roles["extra"]) if len(roles) == 2 else ()
