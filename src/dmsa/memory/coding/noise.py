"""写入噪音的确定性识别: 瞬态噪音(E4)与跨语言/跨表述重复(E5).

两族判定都只用零依赖的确定性特征, 不引入分词器或向量:

- E4 瞬态噪音: 命令/调试输出模式 + 无路径/符号/测试/文件名锚点 + 信息密度阈值
  (短句需带瞬态标记, 长文本需大部分行都是调试行)。``docs/note/innovation-and-
  backlog-summary-1205.md`` 的例子「刚才 ping 了一下延迟 20ms」按此拦截;
- E5 跨语言/跨表述重复: 标识符归一(去大小写与 ``_``/``-`` 差异) + 数字/路径字面量
  签名护栏, 在两种文字系统(中/英)之间按硬锚点子集判重。同语言的换述判重留给
  可选的语义视图(会破零依赖, 不在本模块范围)。
"""

from __future__ import annotations

import re

from dmsa.memory.coding.extraction import DEFINITION_RE, PATH_RE, SYMBOL_RE

TEMPORAL = re.compile(
    r"刚才|刚刚|现在|目前|暂时|今天|昨天|今晚|此刻|眼下"
    r"|\b(?:just|now|currently|moment|second|minute|today|yesterday|ping(?:ed|ing)?)\b",
    re.I,
)
DEBUG_LINE = re.compile(
    r"^\s*\$\s*\w"  # shell 提示符后的命令
    r"|\bPING\b|\brtt\b|\bmin/avg/max\b"
    r"|[\d.]+\s*ms\b|\btime[=:]\s*[\d.]+"
    r"|\bHTTP/\d[\d.]*\s+\d{3}\b|Process exited with code \d+"
    r"|\breal\s+\d+m[\d.]+s|\btotal\s+\d+\b"
    r"|\bdrwx|\brequirements already satisfied\b"
    r"|\b\d{2}:\d{2}:\d{2}\b|^\s*\d{1,3}%",
    re.I,
)
FILENAME = re.compile(
    r"\b[\w-]+\.(?:py|js|ts|jsx|tsx|go|rs|java|c|cpp|h|md|json|ya?ml|toml|txt|sh)\b"
)
# 协议版本串(如 "HTTP/1.1")会被 PATH_RE 误当路径, 末段是版本号的不算锚点.
VERSIONISH = re.compile(r"^(?:[A-Za-z]+/)*\d+(?:\.\d+)*$")
FENCE = re.compile(r"```")
WORD = re.compile(r"[A-Za-z][A-Za-z0-9_]*")
NUMBER = re.compile(r"\d+(?:\.\d+)?")
CJK = re.compile(r"[一-鿿]")


def _anchors(text: str) -> tuple[str, ...]:
    """返回文本里的结构锚点: 路径、符号、测试引用、代码围栏与文件名."""
    paths = [p for p in PATH_RE.findall(text) if not VERSIONISH.fullmatch(p)]
    return tuple(
        dict.fromkeys(
            (
                *paths,
                *SYMBOL_RE.findall(text),
                *DEFINITION_RE.findall(text),
                *FILENAME.findall(text),
                *(["```"] if FENCE.search(text) else ()),
            )
        )
    )


def is_transient_noise(text: str) -> bool:
    """判定一段文本是否是应拦截的瞬态噪音.

    必须同时满足: 有调试/命令输出信号、没有任何结构锚点、且信息密度低——
    短句(不超过 60 字符)还必须带瞬态标记(刚才/ping/now…), 长文本则要求
    至少 60% 的非空行是调试行。任何锚点或结构化引用出现即放行。
    """
    lines = [line for line in text.splitlines() if line.strip()]
    if not lines or _anchors(text):
        return False
    signals = [line for line in lines if DEBUG_LINE.search(line)]
    if not signals:
        return False
    stripped = text.strip()
    if len(stripped) <= 60:
        return bool(TEMPORAL.search(stripped))
    return len(signals) * 5 >= len(lines) * 3


def _hard_anchors(text: str) -> frozenset[str]:
    """标识符归一后的硬锚点: 原词含大写/数字/下划线才计入, 去大小写与分隔符差异."""
    hard = (
        re.sub(r"[_\-]", "", token.lower())
        for token in WORD.findall(text)
        if any(ch.isupper() or ch.isdigit() or ch == "_" for ch in token)
    )
    return frozenset(hard)


def _literal_signature(text: str) -> tuple[str, ...]:
    """数字与路径字面量签名: 值不同即视为不同内容, 不允许被骨架化抹平."""
    return tuple(sorted([*NUMBER.findall(text), *(p.casefold() for p in PATH_RE.findall(text))]))


def _script_profile(text: str) -> str:
    """按文字系统归类: 中文占比高为 cjk, 否则 ascii(混合按比例高者)."""
    cjk = len(CJK.findall(text))
    ascii_letters = sum(1 for ch in text if ch.isascii() and ch.isalpha())
    total = cjk + ascii_letters
    if total == 0:
        return "ascii"
    return "cjk" if cjk * 10 >= total * 4 else "ascii"


def cross_script_duplicate(text: str, other: str) -> bool:
    """跨语言/跨表述判重: 两种文字系统间按硬锚点子集对齐.

    仅当一边以中文为主、另一边以 ASCII 为主, 数字/路径字面量签名完全一致,
    且较少一侧的硬锚点(至少 2 个)是另一侧的子集时判为重复。同语言文本不适用
    (换述判重留给语义视图), 字面量不同直接否决。
    """
    if _script_profile(text) == _script_profile(other):
        return False
    if _literal_signature(text) != _literal_signature(other):
        return False
    left, right = _hard_anchors(text), _hard_anchors(other)
    small, large = (left, right) if len(left) <= len(right) else (right, left)
    return len(small) >= 2 and small <= large
