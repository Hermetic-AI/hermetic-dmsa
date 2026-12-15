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
