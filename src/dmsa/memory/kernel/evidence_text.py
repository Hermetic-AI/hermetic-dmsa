"""从原句识别可作答成分和必要限制，合并同版、同源且交集相符的区间。"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import replace

from dmsa.memory.coding.packing import token_set
from dmsa.memory.kernel.evidence_models import EvidenceCandidate, FacetSpec
from dmsa.memory.kernel.evidence_scope import dated_expiry, parallel_parts
from dmsa.memory.kernel.relevance_intent import (
    extra_support,
    priority_hits,
    scope_hits,
    subject_query,
    terms,
)
from dmsa.memory.kernel.span_boundaries import comparable
from dmsa.memory.kernel.support_spec_lexicon import (
    AMOUNT,
    VALIDITY,
    QueryComponent,
    general_topics,
    qualified_subject,
)

# 原句切分点: 中英文句读与换行, 标点跟随上一句保留。
_SENTENCE_SPLIT = re.compile(r"(?<=[。；;！!？?\n])|(?<=\.)(?=\s)")

# 否定与限制标记: 命中原句即为必要原句, 裁剪掉会反转含义。
GUARD_MARKERS_WORDS = (
    "不变 仍然 维持 待定 未确定 未明确 暂定 不适用 不适用于 不包含 不包括 "
    "仅限 仅适用于 仅在 除外 除非 不得 不再 作废 取消 以最新 为准"
)
GUARD_MARKERS = tuple(GUARD_MARKERS_WORDS.split())

# 明确引用标记: 出现在被引用对象之前, 才算显式引用。
_REFERENCES = "见 按 依据 参见 如上 下述 引用 依照 根据 适用"
REFERENCE_MARKERS = tuple(_REFERENCES.split())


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
        or re.search(r"前提(?!交)", sentence)
        or re.search(
            r"\b(?:only|not|no|unless|except|never|pending|tbd|excluding|unchanged|remain)\b",
            sentence,
            re.I,
        )
    )


_NUMBER = r"(?<![A-Za-z0-9_.])\d+(?:,\d{3})*(?:\.\d+)?"
_CURRENCY = (
    r"(?:元(?!素)|人民币|美元|欧元|[¥￥$€£]|"
    r"(?:cny|yuan|rmb|usd|gbp|eur|pounds?|dollars?|euros?)(?![A-Za-z_]))"
)
_AMOUNT = re.compile(
    rf"{_NUMBER}\s*{_CURRENCY}|(?<![A-Za-z_]){_CURRENCY}\s*\d+(?:\.\d+)?(?![\dA-Za-z_])",
    re.I,
)
_UNKNOWN = re.compile(
    r"待定|未确定|未明确|不适用|无上限|\b(?:pending|tbd|unlimited|not applicable)\b", re.I
)
_DATE = re.compile(
    r"(?<![一二三四五六七八九十])(?:十[一二]?|[一二三四五六七八九])月"
    r"(?:[一二三四五六七八九]|[二]?十[一二三四五六七八九]?|三十一?)[日号]|"
    r"\d{4}[-年/]\d{1,2}|\d{1,2}月\d{1,2}日|\d+\s*(?:天|个月|年|days?\b|months?\b|years?\b)",
    re.I,
)


def matches(text: str, word: str) -> bool:
    """英文和数字按独立标记匹配，汉字允许紧邻数字。"""
    if word and word[0].isdigit():
        return bool(re.search(rf"(?<![\d.]){re.escape(word)}(?!\d|\.\d)", text))
    if word and word.isascii() and word[0].isalnum():
        return bool(re.search(rf"(?<![A-Za-z0-9_]){re.escape(word)}(?![A-Za-z0-9_])", text, re.I))
    return word in text


def _answers(text: str, spec: FacetSpec) -> bool:
    """只约束内置成分，不覆盖调用方显式给出的关键词规格。"""
    if spec.facet == AMOUNT.name and spec.label == AMOUNT.label:
        return any(
            _AMOUNT.search(line) and not _UNKNOWN.search(line) for line in split_sentences(text)
        )
    marked = any(matches(text, word) for word in spec.keywords)
    if spec.facet == VALIDITY.name and spec.label == VALIDITY.label:
        return any(
            (_DATE.search(line) or dated_expiry(line))
            and not _UNKNOWN.search(line)
            and any(matches(line, word) for word in spec.keywords)
            for line in split_sentences(text)
        )
    return marked


def facet_hits(text: str, specs: Sequence[FacetSpec]) -> frozenset[str]:
    """主题关键词和可验证的成分各自匹配，绝不把主题计作金额。"""
    return frozenset(spec.facet for spec in specs if _answers(text, spec))


def answer_facets(text: str, specs: Sequence[FacetSpec], query: str) -> frozenset[str]:
    """仅在同一句中对齐主体、版本、范围和单位。主题提示只辅助排序。"""
    answers = [spec for spec in specs if spec.facet in {"amount", "validity", "exception"}]
    if not answers:
        hits = facet_hits(text, specs)
        if not hits and re.search(r"\band\b", query, re.I):
            hits = frozenset("topic:" + t for t in terms(subject_query(query)) & terms(text))
        primary = priority_hits(query, text)
        if primary:
            return primary
        return hits | scope_hits(query, text)
    scope = scope_hits(query, text)
    query = subject_query(query)
    result: set[str] = set()
    for line in split_sentences(text):
        hits = facet_hits(line, answers)
        if extra_support(query, line) and aligned(query, line):
            result.add("context")
        if not hits and not _UNKNOWN.search(line):
            continue
        if not aligned(query, line, status=bool(_UNKNOWN.search(line))):
            # 通用条款能证明业务规则，但不能证明特定主体适用。
            context = general_topics(line, query, specs)
            if context and "amount" in hits:
                result.update({"general", *context})
            continue
        if _UNKNOWN.search(line):
            result.add("status")
        result.update(hits)
        if hits & {"amount", "validity"}:
            result.update(
                "topic:" + spec.facet
                for spec in specs
                if spec not in answers and any(matches(line, w) for w in spec.keywords)
            )
    return (frozenset(result) | scope) if result else frozenset()


_UNITS = (
    r"人民币|(?<!美)(?<!欧)元|[¥￥]|\b(?:yuan|rmb|cny)\b",
    r"美元|\$|\b(?:usd|dollars?)\b",
    r"欧元|€|\b(?:eur|euros?)\b",
    r"£|\b(?:gbp|pounds?)\b",
)
_KEYS = re.compile(
    r"(?<![a-z0-9])v\d+(?:\.\d+)*|第?\d+版|"
    r"\d{4}年|\d{1,2}月|\d{1,2}日|(?:version|版本)\s*\d+(?:\.\d+)*|"
    r"[甲乙丙丁戊己庚辛壬癸]表|table\s+[a-z0-9]+\b",
    re.I,
)


def aligned(query: str, line: str, *, status: bool = False) -> bool:
    """核对明确限定，缺少限定的裸数值不能独立证明某一主体的标准。"""
    if parts := parallel_parts(query):
        return any(aligned(part, line, status=status) for part in parts)
    query = subject_query(query)
    original = query
    query, line = comparable(query), comparable(line)
    if not status and any(
        re.search(unit, query, re.I) and not re.search(unit, line, re.I) for unit in _UNITS
    ):
        return False
    if not set(_KEYS.findall(query)) <= set(_KEYS.findall(line)):
        return False
    for value in re.findall(r"\d+(?:\.\d+)?(?=\s*(?:元|美元|欧元|yuan|usd))", query, re.I):
        if not re.search(rf"(?<![\d.]){re.escape(value)}\s*{_CURRENCY}", line, re.I):
            return False
    # 中文常见「主体 + 业务 + 问法」，不列举城市或人名。
    prefix = re.split(r"住宿|差旅|出差|报销|上限|限额|额度|费用|价格|预算|金额|标准|有效期", query)[
        0
    ]
    if prefix != query:
        prefix = prefix.partition("的适用")[0]
        prefix = _KEYS.sub(" ", prefix)
        for term in re.findall(r"[\u4e00-\u9fff]{2,}", prefix):
            term = re.sub(r"^(?:请问|请查|查询|关于|在)|的$", "", term)
            if len(term) >= 2 and term not in line:
                return False
    return qualified_subject(original, line)


def bound_facets(item: EvidenceCandidate, specs: Sequence[FacetSpec]) -> frozenset[str]:
    """适配器输出也必须按原句重新核验，防止旧路径的子串命中绕过约束。"""
    facets = item.facets | facet_hits(item.text, specs)
    for spec in specs:
        if isinstance(spec, QueryComponent) and not any(
            _answers(line, spec) and aligned(spec.query, line)
            for line in split_sentences(item.text)
        ):
            facets = facets - {spec.facet}
    return facets


def keyword_sentences(text: str, keywords: Sequence[str]) -> tuple[str, ...]:
    """取出包含指定关键词的原句."""
    if not keywords:
        return ()
    return tuple(
        sentence
        for sentence in split_sentences(text)
        if any(matches(sentence, keyword) for keyword in keywords)
    )


def required_sentences(
    text: str,
    specs: Sequence[FacetSpec],
    facets: frozenset[str],
) -> tuple[str, ...]:
    """保留命中要素的原句，无直接命中时保留整段。"""
    if not facets:
        return ()
    sentences = tuple(line for line in split_sentences(text) if facet_hits(line, specs) & facets)
    return sentences or (text.strip(),)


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


def coalesce(items: Sequence[EvidenceCandidate]) -> list[tuple[EvidenceCandidate, tuple[str, ...]]]:
    """按同源同版半开区间合并逐字相符的交集，保留逻辑成员到物理块的对应。"""
    parts: list[tuple[EvidenceCandidate, tuple[str, ...]]] = []
    for item in items:
        owners: tuple[str, ...] = (item.id,)
        if item.source and item.span and item.span[1] - item.span[0] == len(item.text):
            for previous, members in reversed(parts.copy()):
                if not previous.span or not item.span or previous.source != item.source:
                    continue
                if (previous.revision, previous.valid_from, previous.valid_to, previous.date) != (
                    item.revision,
                    item.valid_from,
                    item.valid_to,
                    item.date,
                ):
                    continue
                a, b = previous.span
                c, d = item.span
                lo, hi = max(a, c), min(b, d)
                if lo >= hi or b - a != len(previous.text):
                    continue
                if previous.text[lo - a : hi - a] != item.text[lo - c : hi - c]:
                    continue
                text = (
                    (previous.text[: lo - a] or item.text[: lo - c])
                    + item.text[lo - c : hi - c]
                    + (previous.text[hi - a :] or item.text[hi - c :])
                )
                parts.remove((previous, members))
                owners = members + owners
                item = replace(previous, text=text, span=(min(a, c), max(b, d)))
        parts.append((item, owners))
    rank = {item.id: i for i, item in enumerate(items)}
    return sorted(parts, key=lambda part: rank[part[0].id])
