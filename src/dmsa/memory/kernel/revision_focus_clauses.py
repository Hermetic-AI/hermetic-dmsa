"""区分查询指令、版本状语和事实成分，保留主体及属性的限定语。"""

import re

from dmsa.memory.kernel.revision_focus_records import lookup

_ZH_VERSION = r"(?:所查|所选|指定|请求|选定|查询)(?:的)?(?:记录|历史|数据)?版本"
_EN_VERSION = (
    r"(?:at|in|for|as of) (?:the )?(?:requested|selected|specified|chosen) "
    r"(?:revision|version|snapshot)"
)
_OUTPUT = re.compile(
    r"(?:[？?。.,，]\s*)(?:(?:请)?(?:只|仅)(?:要|给出|返回|提供|输出)(?:对应|相关|查询)?的?(?:结果|值|答案|决定)"
    r"|(?:please )?(?:give|return|show|provide) (?:just|only) "
    r"(?:(?:that|the|this) )?(?:answer|value|decision|result))$"
)
_DIRECTIVE = re.compile(
    r"^((?:请|麻烦)?(?:帮我)?)(?:只|仅)(?=查|核对|确认|告诉我)"
    r"|^(?:please )?(?:give|show|return|provide|find|tell)(?: me)? (?:just|only) "
)


def question(text: str) -> str:
    """仅清理无具体时间或版号的请求说明，历史上界由外层保证。"""
    text = _OUTPUT.sub("", text.casefold().strip().rstrip("？?。."))
    text, _ = lookup(text)
    text = re.sub(rf"^(?:(?:按|根据|依照){_ZH_VERSION}|{_EN_VERSION})[,，]\s*", "", text)
    text = re.sub(rf"[,，]\s*(?:以{_ZH_VERSION}为准|按{_ZH_VERSION})$| {_EN_VERSION}$", "", text)
    return _DIRECTIVE.sub(lambda m: m[1] if m[1] is not None else "find ", text)


_ZH_PREFACE = re.compile(r"^(?:请)?(?:记住|记好|记录|记下|登记)(?:一下)?[，,:：]\s*")
_ZH_EFFECT = re.compile(
    r"^(?:从现在起|即日起|即刻生效|立即生效|(?:再|再次)?(?:作|做)?更正)[，,:：]\s*"
)
_ZH_END = re.compile(r"[，,](?:以(?:此|这个|本次)为准|(?:即刻|立即)(?:执行|生效))$")
_EN_EFFECT = re.compile(r"^(?:effective (?:immediately|now)|from now on|correction)[:,]\s*")


def _zh_fact(text: str) -> str:
    """以谓词为界将倒置的宾语和属性还原为主题在前的陈述。"""
    text = _ZH_PREFACE.sub("", text)
    effective = bool(_ZH_EFFECT.match(text) or _ZH_END.search(text))
    text = _ZH_END.sub("", _ZH_EFFECT.sub("", text))
    if match := re.fullmatch(
        r"(.+?)(?:已)?(?:决定|确认)?(?:更换|变更|调整)([^，,]+)[，,]新([^，,]+?)(?:是|为)([^，,]+)",
        text,
    ):
        owner, field, label, value = match.groups()
        if (
            label in {"值", "选项", "结果"}
            or field.endswith(label)
            or (field.endswith(("点", "位置", "场地")) and label in {"地点", "位置", "地址"})
        ):
            return f"{owner}{field}改为{value}"
    if re.search(r"[,，]", text):
        return text
    if match := re.fullmatch(r"(.+?)(?:确认|决定)?(?:采用|选用|选择|任命)(.+?)作为(.+)", text):
        text = f"{match[1]}{match[3]}是{match[2]}"
    text = re.sub(r"(?:本次|这次)?(?:选定|选出|登记|记录|确定)的(?=.+[是为])", "", text, count=1)
    if match := re.fullmatch(r"(.+?)重新(?:确定|选定|指定|设置)(.+?)[为是](.+)", text):
        return f"{match[1]}{match[2]}改为{match[3]}"
    if effective and (match := re.fullmatch(r"(.+?)(?<![定改换整更])是(.+)", text)):
        return f"{match[1]}改为{match[2]}"
    return text


def _en_fact(text: str) -> str:
    """还原前置所属短语、被动选择和宾语补足语，保持值与主题分离。"""
    effective = bool(_EN_EFFECT.match(text))
    text = _EN_EFFECT.sub("", text)
    if match := re.fullmatch(
        r"(?:(final |latest )?(correction|update|revision) )?(?:for|regarding) "
        r"([^,:—]+?)\s*[,：:—]\s*([^,:—]+)",
        text,
    ):
        effective |= bool(match[2])
        text = f"{match[3]} {match[4]}"
        if match[1]:
            return re.sub(r" is ", " is finally ", text, count=1)
    if "," in text:
        return text
    if match := re.fullmatch(r"(?:the )?new (.+?) (?:for|of) (.+?) is (.+)", text):
        return f"{match[2]} {match[1]} changed to {match[3]}"
    if match := re.fullmatch(r"(.+?) (?:chosen|picked|selected|designated) by (.+?) is (.+)", text):
        text = f"{match[2]} {match[1]} is {match[3]}"
    elif match := re.fullmatch(r"(?:please )?(?:record|note|register|save) (.+?) as (.+)", text):
        text = f"{match[2]} is {match[1]}"
    elif match := re.fullmatch(
        r"(.+?) (now )?(?:picked|chose|selected|lists|names|designates|chooses) "
        r"(.+?) (?:as|for) (?:its |the )?(.+)",
        text,
    ):
        effective |= bool(match[2])
        text = f"{match[1]} {match[4]} is {match[3]}"
    if effective:
        return re.sub(r" is ", " changed to ", text, count=1)
    return text


def assertion(text: str) -> str:
    """只归一可解释的单一断言，未知分句保留给歧义检查。"""
    return _zh_fact(text) if re.search(r"[\u3400-\u9fff]", text) else _en_fact(text)
