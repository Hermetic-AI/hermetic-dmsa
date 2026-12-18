"""核对通知的独立期限分句。只允许向前关联相邻的正文。"""

from __future__ import annotations

import re

from dmsa.memory.kernel.effective_focus_dates import is_label

# 只匹配整段时间说明。日期后引出另一项业务时，不得让它修饰前句。
_INTRO = re.compile(
    r"自|从|截至|截止到?|effective(?: from| as of| on)?|(?:valid )?(?:until|through)|"
    r"(?:starting|beginning)(?: on)?|as of"
)
_TAIL = re.compile(
    r"(?:(?:当日|当天|零时|零点)?(?:起|开始)?(?:正式)?(?:生效|实施|施行|执行|适用|有效)?|"
    r"(?:当日|当天|日终)?(?:结束(?:后失效)?|截止|到期|为止)|onwards?)"
    r"(?:[, ]*\(?(?:不?(?:含|包括)(?:当日|当天|本日)?|inclusive|exclusive|included|excluded)\)?)?"
    r"[.。]?"
)
_SITE = re.compile(
    r"^(?:at (?:the )?([a-z'-]+(?: [a-z'-]+){0,5})|"
    r"([\u3400-\u9fff]{2,24})(?:通知|公告|通告))\s*[:,]\s*"
)
_NOTICE = re.compile(r"通知|公告|通告|安排|\b(?:notice|announcement|bulletin|arrangement)\b")
_VALID = re.compile(
    r"生效|有效|到期|截止|现行|适用|\b(?:effect|effective|expiry|expiration|"
    r"in force|valid|applies)\b"
)


def temporal_clause(prefix: str, suffix: str) -> bool:
    """首尾须同时为时间成分，单独的时间标签沿用日期解析器。"""
    left, right = prefix.strip(), suffix.strip()
    if not left and is_label(left, right):
        return True
    if left and not (_INTRO.fullmatch(left) or is_label(left)):
        return False
    return bool(_TAIL.fullmatch(right))


_PRICE = re.compile(r"价格|票价|租金|收费|费用|多少钱|\b(?:price|cost|rent|fee|charge|fare)\b")
_AMOUNT = re.compile(r"[€$£¥元]|\b(?:eur|usd|dollars?|pounds?)\b")


def notice_subject(request: str, body: str) -> tuple[str, bool]:
    """分离署名和事项。仅明确索取该发布方的有效公告时允许按署名匹配。"""
    site = _SITE.match(body.strip())
    if not site:
        return body, False
    name = site[1] or site[2]
    named = name in request
    if site[1]:
        named = bool(re.search(rf"\b{re.escape(name)}\b", request))
    if not named and _NOTICE.search(request):
        return "", False
    content = body.strip()[site.end() :]
    if _PRICE.search(request) and not (_PRICE.search(content) or _AMOUNT.search(content)):
        return "", False
    requested = bool(named and _NOTICE.search(request) and _VALID.search(request))
    return content, requested
