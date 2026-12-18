"""识别要求附凭据的单行记录。只作相关性判断，不决定日期是否生效、版本或签批权。"""

from __future__ import annotations

import re

from dmsa.memory.kernel.effective_focus_dates import Stamp, dates, folded

# 历史视图由调用者限定。这里仅处理独立的版本标志，不删除正文中的版本号。
_HISTORY = re.compile(
    r"(?:^|[.?!,;。？！；])\s*(?:(?:the )?(?:first|original|initial) "
    r"(?:edition|version|revision) only|(?:只|仅)(?:取|看|查|要)(?:第一版|初版|原版))[.。!！]?$"
)
_DAY = re.compile(
    r"\b(?:(?:the )?(?:requested|specified|selected|given)|that) (?:date|day)\b"
    r"|当天|当日|那天|(?:指定|所查|查询|选定)日期"
)
_CLAUSE = re.compile(
    r"\b(?:date|time|validity|effective date) (?:condition|clause|restriction|limit|term)s?\b"
    r"|(?:日期|时间|生效|有效期)(?:条件|条款|限制|范围)|有效期"
)
_SIGN = re.compile(r"签(?:字|署|批|发|名)|\b(?:sign|signed|signing|signature|signatory)\b")
_RULE = re.compile(r"规则|规定|要求|\b(?:rules?|requirements?|polic(?:y|ies))\b")
_MISSING = re.compile(r"留空|返回空|\b(?:blank|empty|nothing)\b")
_INVALID = re.compile(
    r"草案|初稿|讨论稿|仅供讨论|尚待|未定|提议|待定|暂无|未确定|未记录|作废|撤销|还没|未签|无人签|没有签|不适用"
    r"|\b(?:draft|proposal|proposed|pending|tbd|revoked|cancelled|unknown|unspecified|"
    r"unsigned|might|may have|could|never|not|tentative|no longer|"
    r"unconfirmed|unavailable|missing)\b"
)
_UPDATED = re.compile(
    r"\b(?:latest|correction|amended|updated|revised|"
    r"(?:second|third|fourth|fifth|final|later|new) (?:edition|version|revision)|"
    r"(?:version |v)(?:[2-9]|[1-9]\d+))\b"
    r"|最新|修正|勘误|修订|改为|最后一?版|第[二三四五六七八九十2-9]版"
)
_DATE_MARK = re.compile(
    r"有效日|截至|执行到|生效|起(?:执行|适用|有效)|开始执行|有效(?:期)?(?:至|到)|截止|到期|届满|失效|为止"
    r"|\b(?:valid|effective|expires?|expiration|expiry|begins?|ends?|starts?|starting|"
    r"through|until|takes? effect)\b"
)
_SIGN_RULE = re.compile(
    r"必须|只有|唯有|唯一|只承认|才(?:算|有效)|仅.+(?:可|能)"
    r"|\b(?:only|must|requires?|needs?|sole|counts?)\b"
)
_SIGNED = re.compile(
    r"(?:已经?|正式|完成)(?:由[\w·]{1,8})?签(?:字|署|批|发|名)|签(?:字|署|名)(?:确认|定案)"
    r"|\bsigned\s+(?:off\b|(?:the\s+)?(?:final|decision|choice|selection|approval|resolution)\b)"
)
# 只剥离位置、词性均明确的检索动作和输出修饰。主体、属性和地点仍需连续匹配。
_PREFIX = re.compile(
    r"^(?:please |can you |could you )?(?:(?:pull|fetch|quote|find|show|look up|retrieve|"
    r"give|return|provide|extract|check|list|copy|i need|what (?:is|was)|"
    r"what (?:did (?:we|they|i) )?(?:agree|settle|decide) on(?: for)?|"
    r"what does the (?:log|record|entry) say about) )?"
    r"(?:the )?(?:applicable )?(?:(?:original )?(?:entry|note|record|figure|rate or quantity) "
    r"(?:for|about|of) (?:the )?)?"
)
_END = re.compile(
    r"(?:\s+(?:and )?(?:(?:quote|include|keep) (?:the )?(?:entry|record|original|text)"
    r"|(?:in effect )?(?:on |for )?(?:the )?(?:requested|specified|selected|given|that) "
    r"(?:date|day)))+$"
)
_ZH_START = re.compile(
    r"^(?:(?:(?:账本|记录|档案)[上里中]|请|帮忙|帮我|我想)?(?:查询|查查|查|找出|翻出|核对|引述|摘录|给出|问)?"
    r"(?:(?:指定日期|当日|当天)适用的)?)"
)
_ZH_END = re.compile(
    r"(?:的原始记录|是怎么定的|是多少|怎么写的|(?:当日|当天|那天)(?:是什么|的)?(?:标准|价格)?"
    r"|和有效期)$"
)
_OUTPUT = re.compile(
    r"(?:\s+(?:and (?:keep|include|quote)|with|including) (?:the )?"
    r"(?:date|time|validity) (?:condition|clause|restriction|limit|term)s?)$"
)
_BOUNDARY = re.compile(r"[。！？!?;；\n]|\.(?=\s|$)")


def _subject(query: str) -> str:
    """去掉首问外围的检索动作、日期回指、原文格式，保留原业务短语和介词。"""
    main = _BOUNDARY.split(query, maxsplit=1)[0].strip()
    if re.search(r"[\u4e00-\u9fff]", main):
        main = re.sub(r"^(?:按(?:所查|指定)日期|(?:要|为了)(?:核账|对账|核实|核对)),\s*", "", main)
        main = _ZH_START.sub("", main.split(",")[0])
        return _ZH_END.sub("", main).strip()
    main = _PREFIX.sub("", main).split(",")[0]
    return _END.sub("", _OUTPUT.sub("", main)).strip()


def _linked(subject: str, sentence: str) -> re.Match[str] | None:
    """禁止从近名机构、其他属性或另一句借主体。"""
    if subject.isascii():
        start = r"(?:^|(?<=the )|(?<=for )|(?<=, )|(?<=: ))"
        end = r"(?=$|[,:;.!?()]|\s+(?:is|was|are|were|at|costs?|equals?|has|requires?)\b)"
    else:
        start = r"(?:^|[, :]|确认|关于|规定|核定)"
        end = r"(?=$|[,。: (]|现?定为|改为|为|是|取|按|选用|采用|由|仅|需|必须|确定)"
    return re.search(start + re.escape(subject) + end, sentence)


def _date_support(sentence: str, stamps: list[Stamp]) -> bool:
    """日期需要与有效期标记在同一限定语内，不能借同句其他业务的起止日期。"""
    for stamp in stamps:
        before = sentence[: stamp.start]
        left = re.split(r"[,()]", before)[-1].strip()
        right = re.split(r"[,()]", sentence[stamp.end :], maxsplit=1)[0].strip()
        if not _DATE_MARK.search(left + " " + right):
            continue
        if not left or re.match(
            r"^(?:自|从|只从|截至|有效|首个有效|最后有效|生效|仅执行|截止|到期|"
            r"(?:(?:first|last) )?"
            r"(?:valid|effective|applies|starts?|ends?|expires?|takes? effect)\b)",
            left,
        ):
            return True
        if re.search(r"\d+\s+[\w%-]+\s+(?:is )?(?:effective from|until|through|valid from)$", left):
            return True
    return False


def _limits(query: str, text: str) -> bool:
    """限制人员或对象的独立短句不能和格式、历史标记一起丢失。"""
    for raw in re.split(r"[,.!?。;]", query)[1:]:
        part = raw.strip()
        if not part or _HISTORY.fullmatch(part):
            continue
        audience = re.match(r"(?:only for|limited to|only during|only in) (.+)", part)
        if audience and not re.search(rf"\b{re.escape(audience[1])}\b", text):
            return False
        limit = re.match(r"(?:只限|仅限|限于|只针对|只能是|仅针对)(.+)", part)
        if limit and limit[1] not in text:
            return False
        if (
            part.endswith(" only")
            and not re.match(r"(?:quote|include|return|give|show) ", part)
            and not re.search(rf"\b{re.escape(part.removesuffix(' only'))}\b", text)
        ):
            return False
    return True


def _signature(sentence: str, match: re.Match[str]) -> bool:
    """完整主题后需直接陈述签批规则，或由已经签署的决定引出主题。"""
    before, after = sentence[: match.start()], sentence[match.end() :].lstrip(", ")
    if _SIGN_RULE.search(after) and _SIGN.search(after):
        return True
    return bool(_SIGNED.search(before) or _SIGNED.search(after.split(",")[0]))


def _value(sentence: str, match: re.Match[str], dated: bool) -> bool:
    """数值须独立于日期，不能把日期的一部分、正文编号或其他字段计为答案。"""
    stamps = dates(sentence)
    if stamps is None or (dated and not _date_support(sentence, stamps)):
        return False
    for stamp in reversed(stamps):
        sentence = sentence[: stamp.start] + " " * (stamp.end - stamp.start) + sentence[stamp.end :]
    before = sentence[: match.start()]
    after = sentence[match.end() :]
    return bool(
        re.match(
            r"\s*(?:,?\s*(?:use|(?:the )?change to) |(?:is|are|was|were|at|costs?|equals?)\s+|"
            r"现?定为|改为|为|是|取|按|[: ])\s*(?:每.|日租)?[$£€¥]?\s*\d",
            after,
        )
        or re.search(r"\b\d+(?:\.\d+)?\s+[\w%-]+\s+for (?:the )?$", before)
    )


def record_match(query: str, line: str, *, require_complete: bool = False) -> bool | None:
    """有明确凭据要求时返回强匹配或拒绝，未识别的问法继续走通用相关性。"""
    q = folded(query)
    history = _HISTORY.search(q)
    dated = bool(_DAY.search(q) and _CLAUSE.search(q))
    signed = bool(_SIGN.search(q) and _RULE.search(q) and (_MISSING.search(q) or require_complete))
    if not (history or dated or signed):
        return None
    subject = _subject(q)
    if len(subject) < 2 or (subject.isascii() and " " not in subject):
        return None
    text = folded(line.replace("\n", ";"))
    if _INVALID.search(text) or (history and _UPDATED.search(text)):
        return False
    for sentence in _BOUNDARY.split(text):
        sentence = sentence.strip()
        match = _linked(subject, sentence)
        if match is None or not _limits(q, sentence):
            continue
        if signed:
            if _signature(sentence, match):
                return True
        elif _value(sentence, match, dated):
            return True
    return False
