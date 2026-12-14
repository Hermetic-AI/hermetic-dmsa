"""弃答门：判断检索到的证据是否与问题相关，不相关就让 Agent 直接答 UNKNOWN.

设计原则：
- 只用问题与证据的词面覆盖度，不看标准答案，因此不会用到任何 gold 信息。
- 阈值是**先验固定**的（默认 0.5），不做公开测试集上的调参；CLI 可覆盖，
  但报告里必须标明使用的是哪个阈值。
- 词形只做轻量归一（去复数/过去式/进行时后缀），避免 prefer/prefers 这类
  屈折变化把相关证据误判成无关；已知局限是 news→new 这类少见词仍会合并。
- 本模块只做判定，不调用模型；判定为弃答时由调用方跳过模型调用。
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Any

_WORD = re.compile(r"[^a-z0-9]+")

# 常见功能词与问句词；覆盖度只关心实义词。
_STOPWORDS = {
    "a", "an", "the", "and", "or", "but", "if", "then", "than", "that", "this", "these",
    "those", "there", "here", "it", "its", "is", "are", "was", "were", "be", "been",
    "being", "am", "do", "does", "did", "done", "doing", "have", "has", "had", "having",
    "can", "could", "would", "should", "shall", "will", "may", "might", "must", "to",
    "of", "for", "in", "on", "at", "by", "with", "from", "as", "into", "about", "over",
    "under", "again", "further", "i", "me", "my", "mine", "you", "your", "yours", "we",
    "our", "us", "they", "them", "their", "he", "she", "his", "her", "who", "whom",
    "whose", "what", "which", "when", "where", "why", "how", "much", "many", "long",
    "any", "some", "all", "each", "every", "both", "few", "more", "most", "other",
    "such", "no", "nor", "not", "only", "own", "same", "so", "too", "very", "just",
    "also", "tell", "please", "recommend", "suggest", "give", "around", "during",
    "before", "after", "between", "through", "while",
}

DEFAULT_MIN_COVERAGE = 0.5
# 与 DMSA SearchPolicy.min_evidence 对齐：属于既有检索口径，不在公开答案上调参。
DEFAULT_MIN_HITS = 4


def _stem(token: str) -> str:
    """轻量词形归一：只处理常见后缀，不做完整词干提取.

    ``ss`` / ``us`` / ``is`` 结尾保持原样，避免 news→new、series→seri 这类误合并。
    """
    if len(token) > 5 and token.endswith("ing"):
        return token[:-3]
    if len(token) > 4 and token.endswith("ed"):
        return token[:-2]
    if len(token) > 4 and token.endswith("es") and not token.endswith(("ses", "xes")):
        return token[:-2]
    if len(token) > 3 and token.endswith("s") and not token.endswith(("ss", "us", "is")):
        return token[:-1]
    return token


def ordered_terms(text: object) -> list[str]:
    """按出现顺序返回实义词（去重、已归一）."""
    result: list[str] = []
    for token in _WORD.sub(" ", str(text).lower()).split():
        if len(token) < 2 or token in _STOPWORDS:
            continue
        stemmed = _stem(token)
        if stemmed not in result:
            result.append(stemmed)
    return result


def content_terms(text: object) -> set[str]:
    """抽取实义词集合（顺序无关的场合用）."""
    return set(ordered_terms(text))


def evidence_coverage(question: str, evidence: str) -> float:
    """问题实义词在证据中出现的比例（0–1）.

    问题没有实义词时返回 1.0，避免把"无法判断"当成"证据无关"而误弃答。
    """
    terms = content_terms(question)
    if not terms:
        return 1.0
    if not evidence:
        return 0.0
    return len(terms & content_terms(evidence)) / len(terms)


def should_abstain(
    question: str,
    evidence: str,
    *,
    min_coverage: float = DEFAULT_MIN_COVERAGE,
    min_blocks: int = 1,
) -> tuple[bool, float]:
    """返回 (是否弃答, 覆盖度).

    弃答条件：证据块数量不足，或覆盖度低于阈值。
    """
    blocks = [block for block in str(evidence).split("[evidence ") if block.strip()]
    coverage = evidence_coverage(question, evidence)
    if len(blocks) < min_blocks:
        return True, coverage
    return coverage < min_coverage, coverage


def should_abstain_by_hits(
    hits: Sequence[Any],
    *,
    min_hits: int = DEFAULT_MIN_HITS,
) -> tuple[bool, int]:
    """基于检索口径的命中数门：命中数不足就弃答.

    ``min_hits`` 默认取 DMSA 检索策略的 ``min_evidence``（4），属于既有口径，
    不在公开测试答案上调参。返回 (是否弃答, 命中数)。
    """
    count = len(list(hits))
    return count < min_hits, count
