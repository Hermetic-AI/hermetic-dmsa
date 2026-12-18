"""解析短数字断言和独立更正说明，禁止把任意前句当作修订依据。"""

import re

_FINAL = re.compile(
    r"(?:这是)?(?:最终|最后)(?:的|一次|一版)?(?:确认|更正|修订|公告|通知|决定)(?:已签字|已生效)?"
    r"|定稿(?:了|来了)?"
    r"|(?:here is |this is )?(?:the |one )?(?:final|last|latest) "
    r"(?:update|change|revision|correction|count|figures?|measurement|decision)"
    r"(?: (?:just )?(?:came in|arrived))?"
)
_NEXT = re.compile(
    r"(?:数字|数值|数量)?(?:又|再次|再度)(?:调整|更正|修改|修订)(?:过|了)?(?:一次)?"
    r"|(?:负责人|主管)?(?:刚|已经|已)?签(?:署)?了新(?:单|通知|文件)"
    r"|(?:we|i) (?:measured|checked|counted|revised|updated) (?:it )?again"
)
_CHANGE = re.compile(
    r"(?:这次|本次|我们|我)?(?:更正|修正|勘误|修订|改动|修改|调整)"
    r"(?:一下|已确定|生效了?|了数字|了数值|后以(?:此|这条)为准)?"
    r"|(?:上一笔|上次|前一条)(?:有误|错了)"
    r"|(?:刚|已)?(?:收到|出了|发布)(?:[\u3400-\u9fff]{1,8}的)?(?:勘误|更正|修订)"
    r"|(?:here is |this is )?(?:a |the )?(?:signed )?(?:correction|revision|update|amendment)"
    r"(?: arrived| is binding| takes effect)?"
    r"|this (?:replaces|supersedes) the (?:first|original) (?:figure|record|entry|value)"
    r"|use (?:this|the) (?:update|revision|correction) instead"
    r"|(?:we|i) (?:amended|revised|corrected|am amending|are amending) the (?:entry|record|value)"
    r"|(?:the )?(?:[a-z]+ ){1,4}issued a (?:correction|revision)"
)
_NUMBER = r"(?:[0-9]+(?:[.][0-9]+)?|[零〇一二两三四五六七八九十百千万亿]+)"
_ZH_VALUE = rf"({_NUMBER}[\u3400-\u9fff]{{0,4}})"
_ONES = r"(?:one|two|three|four|five|six|seven|eight|nine)"
_EN_VALUE = (
    rf"((?:\d+(?:\.\d+)?|zero|{_ONES}|ten|eleven|twelve|"
    r"(?:thir|four|fif|six|seven|eigh|nine)teen|"
    rf"(?:twen|thir|for|fif|six|seven|eigh|nine)ty(?:[- ]{_ONES})?)(?: [a-z]{{1,18}})?)"
)
_ZH = re.compile(
    rf"(?:我(?:们)?确认|经(?:讨论|确认|商议)[，,])?(.+?)"
    rf"(?:现定为|确定为|定为|为|是|取|按){_ZH_VALUE}(?:执行)?"
)
_EN = (
    re.compile(rf"(?:we|i) (?:set|fixed) (.+?) (?:at|to) {_EN_VALUE}"),
    re.compile(rf"(?:the )?(?:figure|value|number|count) for (.+?) is {_EN_VALUE}"),
    re.compile(rf"for (.+?), (?:use|take|record) {_EN_VALUE}"),
    re.compile(rf"(.+?) (?:is|equals) {_EN_VALUE}"),
)
_INVERTED = re.compile(
    rf"(?:we|i) (?:confirm|confirmed|agreed on|settled on|chose) {_EN_VALUE} for (.+)"
)
_SPLIT = re.compile(r"。|\.\s+|[:：]|(?<=一下)，")


def _heading(text: str, body: str) -> str | None:
    """仅识别完整的修订提示，有属性指代时须能在正文核对。"""
    if _FINAL.fullmatch(text):
        return "final"
    if _NEXT.fullmatch(text):
        return "next"
    if _CHANGE.fullmatch(text):
        return "ordinary"
    match = re.fullmatch(r"请(?:更正|修正|修改)(.{2,12})的(?:数字|数值|数量)", text)
    if match and match[1] in body:
        return "ordinary"
    return None


def quantity(text: str) -> tuple[str, str] | None:
    """将单个数量断言转为主题陈述，保留原始行用于交付。"""
    parts = _SPLIT.split(text, maxsplit=1)
    body = parts[-1].strip()
    phase = _heading(parts[0], body) if len(parts) == 2 else ""
    if phase is None or re.search(r"[。！？!?；;]|\.\s", body):
        return None
    if re.search(r"改[成为用]|换[成为]|调整为|更正为|最终|最后|变更为|更新为|重新", body):
        return None
    if match := _ZH.fullmatch(body):
        return match[1] + "是" + match[2], phase
    if match := _INVERTED.fullmatch(body):
        return match[2] + " is " + match[1], phase
    for pattern in _EN:
        if match := pattern.fullmatch(body):
            return match[1] + " is " + match[2], phase
    return None
