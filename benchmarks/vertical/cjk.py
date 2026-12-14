"""CJK 友好的确定性判分与弃答覆盖度.

为什么需要：``benchmarks.vertical.qa`` 与 ``benchmarks.vertical.gate`` 的归一化
用 ``[^a-z0-9]+``，会把中文/日文/韩文整段抹掉，导致：

- substring 与 token-F1 在中文数据上结构性恒为 0；
- 弃答门的词面覆盖度恒为 1.0（问题没有"实义词"），门永远不触发。

本模块只做**评测侧**的补充口径，不改动上述既有模块的默认行为，因此不会影响
任何历史结果的复现。
"""

from __future__ import annotations

import re

_CJK_RANGES = "㐀-䶿一-鿿぀-ヿ가-힯"
_TOKEN_RE = re.compile(f"[{_CJK_RANGES}]|[0-9A-Za-z_]+")
_DROP_RE = re.compile(f"[^0-9A-Za-z_{_CJK_RANGES}]+")
DEFAULT_MIN_COVERAGE = 0.5


def normalize(text: object) -> str:
    """小写化并删除全部空白与标点，只保留 CJK 字符与 ASCII 词字符."""
    return _DROP_RE.sub("", str(text).lower())


def tokens(text: object) -> list[str]:
    """切词：CJK 按单字、ASCII 按词，保持出现顺序（不去重）."""
    return _TOKEN_RE.findall(str(text).lower())


def token_f1(prediction: str, gold: str) -> float:
    """SQuAD 风格 token F1，词项来自 :func:`tokens`."""
    pred_tokens = tokens(prediction)
    gold_tokens = tokens(gold)
    if not pred_tokens or not gold_tokens:
        return float(pred_tokens == gold_tokens)
    common = 0
    remaining = list(gold_tokens)
    for token in pred_tokens:
        if token in remaining:
            remaining.remove(token)
            common += 1
    if common == 0:
        return 0.0
    precision = common / len(pred_tokens)
    recall = common / len(gold_tokens)
    return 2 * precision * recall / (precision + recall)


def score_answer(prediction: str, golds: list[str]) -> dict[str, object]:
    """对多个可接受答案取最好结果，返回 ``{"substring": bool, "f1": float}``."""
    normalized_pred = normalize(prediction)
    substring = any(normalize(gold) and normalize(gold) in normalized_pred for gold in golds)
    f1 = max((token_f1(prediction, gold) for gold in golds), default=0.0)
    return {"substring": bool(substring), "f1": round(f1, 4)}


def content_terms(text: object) -> set[str]:
    """抽取用于覆盖度计算的词项集合（单字 CJK + ASCII 词）."""
    return set(tokens(text))


def evidence_coverage(question: str, evidence: str) -> float:
    """问题词项在证据中出现的比例（0–1）.

    问题没有词项时返回 1.0，避免把"无法判断"当成"证据无关"而误弃答。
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
    """返回 (是否弃答, 覆盖度)；判定逻辑与 ``gate.should_abstain`` 一致."""
    blocks = [block for block in str(evidence).split("[evidence ") if block.strip()]
    coverage = evidence_coverage(question, evidence)
    if len(blocks) < min_blocks:
        return True, coverage
    return coverage < min_coverage, coverage
