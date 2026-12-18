"""从查阅请求中分离版本选择和引用格式，不推断具体版号。"""

import re

_FIRST = r"(?:第[一1]版|初版|首版|(?:first|initial) (?:edition|version|revision))"
_CURRENT = (
    r"(?:最新|当前|现行|最后)(?:一笔|一条|的?(?:记录|数字|数值|结果|版本))"
    r"|(?:指定|所选|请求)(?:的)?版本(?:当时|中)?的?(?:数字|数值|记录|值)"
    r"|(?:latest|current|last) (?:entry|record|figure|value|version)"
    r"|(?:figure|value|number) (?:in force )?at the (?:requested|selected|specified) "
    r"(?:revision|version)"
)
_SELECT = re.compile(
    rf"[。？?.!]\s*(?:请)?(?:只|仅)(?:看|要|取|给出|返回|提供)(?P<zh>{_FIRST}|{_CURRENT})$"
    rf"|[.?!]\s*(?:please )?(?:(?:give|show|return) )?(?:only )?(?:the )?"
    rf"(?P<en>{_FIRST}|{_CURRENT})(?: only)?(?:, please)?$"
)
_QUOTE = re.compile(
    r"[。？,，]\s*(?:请)?(?:附上?|找一下|给我看|引用|提供)(?:原话|原句|原文|原始记录)$"
    r"|(?:[.?]\s*| and )(?:please )?(?:quote|cite|show) (?:the )?(?:original )?"
    r"(?:entry|record|note|text)$"
)
_ZH_REQUEST = re.compile(
    r"^(?:请|我想|麻烦)?(?:帮忙|帮我)?(?:翻出|找出|调出|查查|查找|核对|查询|查看)(?:一下)?"
)
_EN_REQUEST = re.compile(
    r"^(?:(?:can you |please )?(?:pull|retrieve|look up|show me|find)|i (?:need|want)) "
    r"(?:(?:the )?(?:original )?(?:entry|note|record) (?:for|about|on) )?"
    r"|^what (?:did (?:we|you) (?:settle|agree) on for|does the (?:log|record|book) say about) "
)


def lookup(text: str) -> tuple[str, bool]:
    """仅剥离可完整识别的指令，第一版要求单独标记。"""
    first = False
    if marker := _SELECT.search(text):
        first = bool(re.fullmatch(_FIRST, marker["zh"] or marker["en"]))
        text = text[: marker.start()]
    text = _QUOTE.sub("", text).rstrip("？?。.")
    if _ZH_REQUEST.match(text):
        text = _ZH_REQUEST.sub("查询", text)
        text = re.sub(r"的(?:原始)?(?:记录|原文|原句)$", "", text)
    if re.search(r"(?:是)?怎么(?:定|写|记录|登记)的$", text):
        text = re.sub(r"^(?:账本|记录|登记簿|日志)(?:上|里|中)", "", text)
        text = re.sub(r"(?:是)?怎么(?:定|写|记录|登记)的$", "是多少", text)
    return _EN_REQUEST.sub("find ", text), first
