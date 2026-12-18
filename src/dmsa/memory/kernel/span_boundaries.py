"""句界判定: 中英混排文本的句末标点。

中文句末标点（。！？；）与半角 ``!?;`` 之外, 英文文本还需要句号 ``.``。
但句号同时出现在小数、缩写与域名里, 因此不能无条件当句界:

* ``3.5`` —— 后面不是空白, 不是句界;
* ``500.`` —— 后面是空白, 是句界;
* ``Mr.`` / ``e.g.`` / ``U.S.`` —— 常见缩写, 不是句界;
* ``A.`` —— 单字母缩写（首字母）, 不是句界。

判定只看句号**后面一个字符**与**前面那个词**, 不做猜测, 也不改动原文。
"""

from __future__ import annotations

import re
import unicodedata

# 中文句末标点与半角感叹/问号/分号。
TERMINATORS = "。！？!?；;"

# 常见英文缩写: 句号紧跟这些词时不视为句界。
ABBREVIATIONS = frozenset(
    {
        "mr",
        "mrs",
        "ms",
        "dr",
        "prof",
        "sr",
        "jr",
        "st",
        "vs",
        "etc",
        "e.g",
        "i.e",
        "fig",
        "no",
        "inc",
        "ltd",
        "co",
        "dept",
        "est",
        "approx",
        "u.s",
        "u.k",
        "a.m",
        "p.m",
    }
)

# 句号前紧邻的词（允许带点与数字, 以便识别 "e.g." 与 "500." 这类）。
_WORD_BEFORE_DOT = re.compile(r"[A-Za-z0-9.]+$")


def english_dot_ends_sentence(text: str, index: int) -> bool:
    """判断 ``text[index]`` 处的英文句号是否为句界。

    规则: 后面必须是空白或行尾; 前面那个词不能是常见缩写, 也不能是单字母。
    """
    following = text[index + 1] if index + 1 < len(text) else ""
    if following and not following.isspace():
        return False
    match = _WORD_BEFORE_DOT.search(text[:index])
    token = match.group().lower().strip(".") if match else ""
    if not token or token in ABBREVIATIONS:
        return False
    return not (len(token) == 1 and token.isalpha())


def ends_sentence(text: str, index: int) -> bool:
    """该位置的字符是否为句末标点（中英混排）。"""
    char = text[index]
    if char in TERMINATORS:
        return True
    return char == "." and english_dot_ends_sentence(text, index)


def has_sentence_end(content: str) -> bool:
    """一段文本里是否含句末标点（用于标题判定）。"""
    return any(ends_sentence(content, index) for index in range(len(content)))


__all__ = [
    "ABBREVIATIONS",
    "TERMINATORS",
    "ends_sentence",
    "english_dot_ends_sentence",
    "has_sentence_end",
]


def normalize(text: str) -> str:
    """仅供匹配使用。换行折叠，兼容全角、组合音标和大小写。"""
    return unicodedata.normalize("NFKC", text.replace("\r\n", "\n")).casefold()


def normalized_spans(text: str, quote: str) -> tuple[tuple[int, int], ...]:
    """只接受归一化单元两端的边界，禁止把展开字符的一半映射成整字。"""
    target = normalize(quote)
    if not target:
        return ()
    if text.isascii() and "\r\n" not in text:
        folded = text.casefold()
        offsets = None
    else:
        offsets = {0: 0}
        parts = []
        start = size = 0
        while start < len(text):
            end = start + 1
            if text.startswith("\r\n", start):
                end += 1
            while end < len(text) and unicodedata.category(text[end]).startswith("M"):
                end += 1
            part = normalize(text[start:end])
            parts.append(part)
            size += len(part)
            offsets[size] = end
            start = end
        folded = "".join(parts)
    found = []
    pos = folded.find(target)
    while pos >= 0:
        stop = pos + len(target)
        if offsets is None:
            found.append((pos, stop))
        elif pos in offsets and stop in offsets:
            found.append((offsets[pos], offsets[stop]))
        pos = folded.find(target, pos + 1)
    return tuple(found)


_MONTH = re.compile(r"(十二|十一|十|[一二三四五六七八九])月")
_MONTHS = ("", *"一二三四五六七八九十", "十一", "十二")
_UNIT = r"人民币|美元|欧元|日元|港元|英镑|元|美金|usd|eur|cny|rmb|jpy|%|公里|天|晚|人次"
_AMOUNT = re.compile(rf"(?<![\d.])\d+(?:\.\d+)?\s*(?:{_UNIT})")
_CURRENCY = re.compile(
    r"美元|欧元|港元|日元|人民币|英镑|(?<![a-z])(?:usd|eur|cny|jpy|rmb)(?![a-z])|[$¥€£]"
)
_NUMBER = re.compile(r"\d+(?:\.\d+)*")
_FIELD = re.compile(
    rf"(?:表|版本|version|v)\s*\d+(?:\.\d+)*|第[一二三四五六七八九十百\d]+[章节条]"
    rf"|\d+(?:\.\d+)?\s*(?:年|月|日|版|{_UNIT})"
)
_EUR_PRICE = re.compile(
    r"(?<![\w.])(?:(\d+(?:\.\d+)?)[ \t]+)?eur[ \t]+(\d+(?:\.\d+)?)(?!\w|[.,]\d)"
    r"(?![ \t]*(?:%|(?:days?|nights?|hours?)\b))"
)
_BARE_YEAR = re.compile(r"(?<![\w.])(?:19|20)\d{2}(?!\w|\.\d|[ \t]*eur\b)")
_NEGATIVE = re.compile(
    r"除外|例外|不得|不予|不适用|不包括|不含|不允许|禁止|取消|撤销|废止|不再|无需|"
    r"\b(?:not|no|except|unless|excluding|excluded|never)\b"
)


def comparable(text: str) -> str:
    """统一匹配用月份，保留日期、金额和版本的数字边界。"""
    folded = re.sub(r"(?<=\d)\s+(?=[年月日])", "", normalize(text))
    return _MONTH.sub(lambda m: f"{_MONTHS.index(m[1])}月", folded)


def _euro_price(match: re.Match[str]) -> str:
    """匹配用字段将 EUR 前缀转成后缀。仅年份可紧邻前置币种，保留普通后缀金额。"""
    prior, amount = match.groups()
    if prior and not re.fullmatch(r"(?:19|20)\d{2}", prior):
        return match[0]
    return f"{prior or ''} {amount} eur"


def fields(text: str) -> set[str]:
    """精确约束。数值与单位成对匹配，防止 4 月命中 14 月或 500 元命中 500 美元。"""
    if "eur" in text:
        text = _EUR_PRICE.sub(_euro_price, text)
    result = set(_NUMBER.findall(text)) | set(_CURRENCY.findall(text))
    result.update(re.sub(r"\s+", "", match) for match in _FIELD.findall(text))
    if "eur" in result:
        # 年份和价格同值时，集合会折叠两次出现的数字。保留独立年份这一约束。
        result.update(f"{y}年" for y in _BARE_YEAR.findall(text) if f"{y}eur" in result)
    if _NEGATIVE.search(text):
        result.add("<negative>")
    return result


def independent_rate(text: str) -> bool:
    """识别有独立金额的并列记录，不把同段其他年份的价格当作日期限定。"""
    return bool(_AMOUNT.search(normalize(text))) and not re.search(
        r"自.+起|生效|施行|有效期|执行|截至|截止|适用范围|其余|默认|否则|参照|除.+外", text
    )


def extra_condition(text: str) -> bool:
    """补足英文、时间和条件引导词。"""
    return bool(
        _NEGATIVE.search(text.casefold())
        or re.search(
            r"仅当|前提(?!交)|条件|须经|必须|不超过|除.{1,24}外|不予|不得|不计入|不包含|不支持|未满|除去|"
            r"期间|改按|改为|改至|不报销|不享受|未获|另有|但|若|如遇|"
            r"\b(?:only|provided|effective|until|subject to|applies to)\b",
            text,
            re.I,
        )
    )


def conflicts(required: set[str], local: set[str]) -> bool:
    """标题和前后句只能补空位，不能覆盖目标句中不同的年份、月份、表号和版本。"""
    for pattern in (r"\d+年", r"\d+月", r"\d+日", r"表\d+", r"(?:v|版本)\d+(?:\.\d+)*", r"\d+版"):
        if any(re.fullmatch(pattern, word) for word in required - local) and any(
            re.fullmatch(pattern, word) for word in local
        ):
            return True
    return False
