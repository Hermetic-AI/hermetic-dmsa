"""逐请求检索实验。未进入上下文的读写和历史快照保持原路径。"""

from __future__ import annotations

import re
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass

from dmsa.errors import InvalidConfigValueError


@dataclass(frozen=True)
class Trial:
    """独立控制词项保护和词面组内去重。"""

    protect: bool = False
    grouped: bool = False
    temporal: bool = False
    incremental: bool = False
    segment: bool = False


_DEFAULT = Trial()
active_trial = ContextVar("retrieval_trial", default=_DEFAULT)


@contextmanager
def retrieval_trial(
    *,
    protect: bool = False,
    grouped: bool = False,
    temporal: bool = False,
    incremental: bool = False,
    segment: bool = False,
) -> Iterator[None]:
    """仅在当前请求试用候选策略，支持嵌套消融。"""
    if any(type(flag) is not bool for flag in (protect, grouped, temporal, incremental, segment)):
        raise InvalidConfigValueError("检索实验参数必须是布尔值")
    token = active_trial.set(Trial(protect, grouped, temporal, incremental, segment))
    try:
        yield
    finally:
        active_trial.reset(token)


_WIDTH = {n: n - 0xFEE0 for n in range(0xFF01, 0xFF5F)}
_ID = re.compile(r"(?<![A-Za-z0-9_])(?:[A-Za-z0-9]+[-._/:])+[A-Za-z0-9]+(?![A-Za-z0-9_])")
_CUES = re.compile(r"以前|之前|目前|现在|改为|取消|不再|禁止|仅限|撤回|曾经|不|仅")
_SPECIAL = re.compile(
    r"(?<![a-zA-Z0-9_])(?:[A-Z]{1,8}\d{3,}|[a-z]+[A-Z][a-zA-Z0-9]*|[a-zA-Z_]\w*(?=\())(?![a-zA-Z0-9_])"
)


def protected_terms(text: str, terms: list[str], limit: int) -> tuple[str, ...]:
    """仅折叠全角 ASCII，给完整标识符、时间条件和尾部问题保留预算。"""
    identifiers = list(dict.fromkeys(_ID.findall(text)))
    aliases = []
    for key in dict.fromkeys(identifiers[:4] + identifiers[-4:]):
        aliases.append("".join(chr(ord(c) + 0xFEE0) for c in key))
        if re.fullmatch(r"[A-Za-z]{2,}-[0-9]+", key):
            aliases.extend(key.replace("-", c) for c in ("‐", "‑", "–", "－"))
    unique = list(dict.fromkeys([*terms, *aliases]))
    if len(unique) <= limit:
        return tuple(unique)
    symbols = list(dict.fromkeys(_SPECIAL.findall(text)))
    priority = [
        *identifiers[:10],
        *identifiers[-10:],
        *symbols[:5],
        *symbols[-5:],
        *dict.fromkeys(_CUES.findall(text)),
        *list(dict.fromkeys(terms))[-12:],
        *aliases[:8],
        *unique,
    ]
    return tuple(dict.fromkeys(priority))[:limit]


def width_alias(text: str) -> str:
    """检索别名不修改原始文档、路径、定位和向量输入。"""
    return re.sub(r"(?<=[A-Za-z])[‐‑–](?=\d)", "-", text.translate(_WIDTH))


_DISTINCT = re.compile(
    r"\d+(?:[./:-]\d+)*|不再|禁止|撤销|不|没|否|仅|曾经|以前|改为|\b(?:not|never|no)\b", re.I
)


def distinct_claim(left: str, right: str) -> bool:
    """数值、日期或否定条件变化时，禁止用词集相似度合并证据。"""
    return active_trial.get().protect and _DISTINCT.findall(width_alias(left)) != _DISTINCT.findall(
        width_alias(right)
    )


def identifier_matches(query: str, body: str) -> bool:
    """要求完整编号相等，避免相似尾数或编号前缀被误当精确命中。"""
    keys = {s for s in _ID.findall(width_alias(query)) if any(c.isdigit() for c in s)}
    return bool(keys and keys.issubset(_ID.findall(width_alias(body))))
