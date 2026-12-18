"""识别输出约束与本人授权问题。事实核对只在上游已授权的单句中进行。"""

from __future__ import annotations

import re

# 只移除完整的元指令。带新增业务对象的限制语不属于输出格式。
_SOURCE = re.compile(
    r"(?:只|仅)(?:查|看|用|参考|依据|检索)(?:我|本人)(?:自己)?的(?:明确|书面|已有)?"
    r"(?:记录|规定|决定|授权|政策|资料|答复)"
    r"|(?:only\s+)(?:(?:consult|use|check|consider|search)\s+)?my\s+"
    r"(?:(?:own|explicit|recorded|written)\s+)*(?:records?|polic(?:y|ies)|decisions?|notes?|rules?)"
    r"(?:\s+(?:counts?|appl(?:y|ies)))?",
    re.I,
)
_EMPTY = re.compile(
    r"(?:没|无|缺|未)[^，。；？]{0,12}(?:留空|返回空)"
    r"|(?:leave|return|give)\s+(?:blank|empty|nothing)"
    r"(?:\s+if\s+(?:absent|missing|unknown|unstated|unrecorded|unspecified"
    r"|not (?:found|recorded)))?",
    re.I,
)
_NO_SOURCE = r"no (?:applicable |valid |reliable )?(?:record|evidence|entry|source)s?"
_NO_SOURCE += r"(?: applies| exists| (?:is|are) (?:available|found|applicable))?"
_BLANK = r"(?:leave|return|give) (?:blank|empty|nothing)"
_CONDITIONAL = re.compile(
    rf"(?<=[?？。!！;；,，.])\s*(?:if {_NO_SOURCE},?\s*{_BLANK}|{_BLANK} if {_NO_SOURCE}"
    r"|(?:若|如果|如)?(?:当日|当天)?(?:没有|查无|无|缺少|未找到)(?:有效|适用|可靠|相关|明确)?"
    r"(?:记录|证据|依据|条目|结果)[，,]?\s*(?:则|就)?(?:请)?(?:全部)?(?:留空|返回空))[。.!！]?$",
    re.I,
)
_OPTIONAL = re.compile(
    r"(?:you\s+)?(?:may|can|optionally)\s+(?:include|add|append)\s+[^.?!]+"
    r"|若有[^，。]{1,24}(?:也可|可)(?:附上|附加|添加)",
    re.I,
)
_EXCLUDE = re.compile(r"(?:exclude\s+(?:the\s+)?|不含|排除)([\w -]+)", re.I)
_BOUNDARY = re.compile(r"(?<=[?？。!！;；])|(?<=[.])(?=\s)|(?<=[，,])")


def directives(query: str) -> tuple[str, tuple[str, ...]]:
    """从尾部逐句剥离请求格式，另存需要排除的范围。"""
    parts = _BOUNDARY.split(_CONDITIONAL.sub("", query.strip()).rstrip("，,;； "))
    excluded: list[str] = []
    while len(parts) > 1:
        tail = parts[-1].strip(" \n\r\t,，。.!！;；")
        if match := _EXCLUDE.fullmatch(tail):
            excluded.append(match[1].casefold())
        elif tail and not any(p.fullmatch(tail) for p in (_SOURCE, _EMPTY, _OPTIONAL)):
            break
        parts.pop()
    if not parts[0].strip():
        return query, ()
    return "".join(parts).rstrip("，,;； "), tuple(excluded)


def excluded_scope(query: str, line: str) -> bool:
    """禁止输出用户显式排除的对象，英文要求完整词。"""
    core, exclusions = directives(query)
    # 规则的例外必须对应所问对象，不能只凭另一条规则里也出现 except 就通过。
    if re.search(r"\bexceptions?\b", core, re.I):
        match = re.search(
            r"\b(?:the|my|our)\s+([\w' -]+?)\s+(?:rules?|polic(?:y|ies)|regulations?)\b", core, re.I
        )
        if match:
            subject = match[1].casefold()
            if not re.search(rf"\b{re.escape(subject)}\b", line, re.I):
                # 名词短语也可能在原句中以动宾关系出现，此时仍须核对动作。
                obj, _, role = subject.rpartition(" ")
                if not obj or not any(
                    noun == role
                    and re.search(
                        rf"\b{re.escape(verb)}\s+(?:(?:the|my|our)\s+)?{re.escape(obj)}\b",
                        line,
                        re.I,
                    )
                    for verb, noun in _NOUN.items()
                ):
                    return True
    if (
        "例外" in core
        and (
            match := re.search(
                r"^(?:(?:给我|请|只|仅)?(?:摘录|查询|查|取|提供|给出)?)"
                r"([\w-]{2,30}?)的[^。？，]*(?:规定|规则|政策)",
                core,
            )
        )
        and match[1] not in line
    ):
        return True
    for word in exclusions:
        if word.isascii():
            if re.search(rf"\b{re.escape(word)}\b", line, re.I):
                return True
        elif word in line:
            return True
    return False


# 将同一动作的名词形式与动词对应。借入、借出等反向动作不共用词干。
_NOUN = {
    "lend": "loan",
    "sell": "sale",
    "give": "gift",
    "choose": "choice",
    "enter": "entry",
    "access": "access",
    "return": "return",
    "register": "registration",
    "reserve": "reservation",
    "use": "use",
    "buy": "purchase",
    "donate": "donation",
    "share": "sharing",
    "rent": "rental",
}
_DECISION = (
    r"(?:do not |don't |never )?(?:allow|forbid|permit|prohibit|approve|authorize|"
    r"consent to|agree to|refuse to|decline to|reject|can|cannot|may|must not)"
)
_ASK_EN = re.compile(
    r"(?:(?:can|may|could|should)\s+i\s+|"
    r"(?:did|do)\s+i\s+(?:(?:consent|agree|refuse|decline)\s+to\s+|allow\s+|authorize\s+))"
    r"(?P<verb>[a-z]+) my (?P<object>[\w'-]+(?: [\w'-]+){0,6})[?]?",
    re.I,
)
_ASK_ZH = re.compile(
    r"(?:我|本人)的(?P<object>[\w-]{1,40}?)(?:可不可以|可以|能否|能不能|是否允许|能|可)"
    r"(?P<verb>[\u4e00-\u9fff]{1,8}?)吗?[？?]?"
)
_CONSENT_ZH = re.compile(
    r"(?:我|本人)(?:是否|有无|有没有)?(?:同意|允许|批准|拒绝|授权)"
    r"(?P<verb>[\u4e00-\u9fff]{2})(?:我的)?(?P<object>[\w-]{2,40}?)吗?[？?]?"
)
_RULING = r"(?:不|未|没有)?(?:同意|拒绝|允许|禁止|准许|批准|授权|可以|可|能|不得|许可)"
_VERBS = {"捐出": "捐赠", "售出": "出售", "借出": "外借", "卖出": "出售", "寄出": "邮寄"}


def _english(verb: str, obj: str, line: str, consent: bool) -> bool:
    """允许肯定和否定答复，要求本人、行为、完整所有格宾语直接相连。"""
    action = re.escape(verb)
    noun = re.escape(_NOUN.get(verb, verb))
    target = rf"my {re.escape(obj)}"
    gerund = re.escape(verb.removesuffix("e")) + "ing"
    phrase = rf"(?:{action}|{gerund}|{noun}s? of) {target}"
    if consent:
        return bool(
            re.fullmatch(
                rf"i (?:do not |did not |don't |never )?"
                rf"(?:consent|agree|refuse|decline|agreed|refused|consented) to {action} {target}",
                line,
                re.I,
            )
        )
    return bool(
        re.fullmatch(
            rf"(?:i {_DECISION} {phrase}|{target} (?:is|are) (?:not )?"
            rf"(?:available for|approved for) {noun}s?)",
            line,
            re.I,
        )
    )


def policy_answer(core: str, line: str) -> bool | None:
    """显式留空时核对请求的动作与对象，不能用同物品的存放、计划或别人意愿代答。"""
    line = line.strip(" \t\n。.!！")
    if en := _ASK_EN.fullmatch(core.casefold()):
        consent = bool(re.search(r"\b(?:consent|agree|refuse|decline) to\b", core, re.I))
        return _english(en["verb"], en["object"], line, consent)
    zh = _ASK_ZH.fullmatch(core) or _CONSENT_ZH.fullmatch(core)
    if not zh:
        return None
    obj = re.escape(zh["object"])
    verb = zh["verb"]
    variants = {verb, _VERBS.get(verb, verb)}
    variants.update(w for w, v in _VERBS.items() if v == verb)
    action = "(?:" + "|".join(sorted(variants)) + ")"
    mine = rf"(?:我|本人)的{obj}"
    ruling = (
        r"(?:不|未|没有)?(?:同意|拒绝|允许|禁止|批准|授权)" if zh.re is _CONSENT_ZH else _RULING
    )
    return bool(
        re.fullmatch(
            rf"(?:(?:关于|对于)?{mine}[,，]?(?:我|本人)?{ruling}{action}"
            rf"|(?:我|本人){ruling}{action}(?:我的)?{obj})",
            line,
        )
    )


def _department(part: str, line: str) -> bool:
    """同一分句内，机构名作执行者，职能必须逐字相同。"""
    action = part.removesuffix("部门")
    if action == part or len(action) < 2:
        return False
    unit = r"[\u4e00-\u9fff]{2,10}(?:部|处|科|室|中心|组)"
    return bool(
        re.search(rf"{unit}(?:负责)?{re.escape(action)}|{re.escape(action)}由{unit}负责", line)
    )


def chinese_fields(core: str, line: str) -> bool:
    """留空要求下，对象和所问字段须在同一分句出现。"""
    parts = [p for p in re.split(r"[的里？。，]", core) if len(p) >= 2]
    return bool(parts) and any(
        all(p in clause or _department(p, clause) for p in parts)
        for clause in re.split(r"[，、；]", line)
    )
