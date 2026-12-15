"""证据正文分析: 原句切分、否定与限制抽取、子问题匹配与近重比较.

这里全部是确定性文本规则, 不调用任何生成模型; 规则只用于识别"哪些原句不能丢",
不做任何事实判断。
"""

from __future__ import annotations

import re
from collections.abc import Sequence

from dmsa.memory.coding.packing import token_set
from dmsa.memory.kernel.evidence_models import FacetSpec

# 原句切分点: 中英文句读与换行, 标点跟随上一句保留。
_SENTENCE_SPLIT = re.compile(r"(?<=[。；;！!？?\n])")

# 否定与限制标记: 命中原句即为必要原句, 裁剪掉会反转含义。
GUARD_MARKERS: tuple[str, ...] = (
    "不适用",
    "不适用于",
    "不包含",
    "不包括",
    "仅限",
    "仅适用于",
    "仅在",
    "除外",
    "除非",
    "前提",
    "不得",
    "不再",
    "作废",
    "取消",
    "以最新",
    "为准",
)

# 明确引用标记: 出现在被引用对象之前, 才算显式引用。
REFERENCE_MARKERS: tuple[str, ...] = (
    "见",
    "按",
    "依据",
    "参见",
    "如上",
    "下述",
    "引用",
    "依照",
    "根据",
    "适用",
)

# 引用标记与被引用对象的距离上限(字符)。
MARKER_WINDOW = 6


def split_sentences(text: str) -> tuple[str, ...]:
    """把正文切成原句, 保留句末标点."""
    parts = [part.strip() for part in _SENTENCE_SPLIT.split(text) if part.strip()]
    return tuple(parts)


def guard_sentences(text: str) -> tuple[str, ...]:
    """抽取含否定或限制条件的原句; 这些句子被裁掉会反转含义."""
    return tuple(
        sentence
        for sentence in split_sentences(text)
        if any(mark in sentence for mark in GUARD_MARKERS)
    )


def facet_hits(text: str, specs: Sequence[FacetSpec]) -> frozenset[str]:
    """按关键词把正文确定性地落到子问题上."""
    hits = {spec.facet for spec in specs if any(keyword in text for keyword in spec.keywords)}
    return frozenset(hits)


def keyword_sentences(text: str, keywords: Sequence[str]) -> tuple[str, ...]:
    """取出包含指定关键词的原句."""
    if not keywords:
        return ()
    return tuple(
        sentence
        for sentence in split_sentences(text)
        if any(keyword in sentence for keyword in keywords)
    )


def required_sentences(
    text: str,
    specs: Sequence[FacetSpec],
    facets: frozenset[str],
) -> tuple[str, ...]:
    """给出该候选必须留在正文里的核心原句.

    优先取命中子问题关键词的原句; 一个原句都没命中时退回整段正文, 保证
    裁剪一定会被核对出来。
    """
    if not facets:
        return ()
    keywords: list[str] = []
    for spec in specs:
        if spec.facet in facets:
            keywords.extend(spec.keywords)
    sentences = keyword_sentences(text, keywords)
    if sentences:
        return sentences
    return (text.strip(),)


def jaccard(left: str, right: str) -> float:
    """两段正文的 token 集合相似度, 复用装包器的 token 口径."""
    left_tokens = token_set(left)
    right_tokens = token_set(right)
    if not left_tokens or not right_tokens:
        return 0.0
    return len(left_tokens & right_tokens) / len(left_tokens | right_tokens)


def mentions_with_marker(text: str, alias: str, markers: Sequence[str] = REFERENCE_MARKERS) -> bool:
    """判断正文是否在标记词之后直接提到了 alias."""
    if not alias:
        return False
    start = 0
    while True:
        position = text.find(alias, start)
        if position < 0:
            return False
        window = text[max(0, position - MARKER_WINDOW) : position]
        if any(window.endswith(marker) for marker in markers):
            return True
        start = position + 1
