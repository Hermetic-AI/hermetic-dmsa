"""偏好 gold 的内容词覆盖信号；只做词面审计，不推断满足或 polarity.

v3 的大写实体抽取对 ``advanced settings``、``quinoa``、``live music`` 等
非专有名词无效。v4 在实体之外增加内容词集合，使这些题至少可计算覆盖率。
这里刻意复用检索侧的 ``ordered_terms`` 词形归一，并排除评价模板中的泛指词。

限制：``ordered_terms`` 会去掉 not/no 等功能词，因此本模块**不能**识别否定、
条件或推荐语气；命中率绝不能写成 ALIGNED/VIOLATED，也不能作为跳过 judge 的
高置信结论。
"""

from __future__ import annotations

import re

from benchmarks.vertical.gate import ordered_terms

RULE_CONTENT_VERSION = "content-unigrams-v4.1"
_CONTENT_SENTENCE = re.compile(r"(?<=[.!?])\s+")
_CONTENT_PREFER_MARKERS = (
    "would prefer",
    "prefer ",
    "prefers ",
    "prefers,",
    "appreciate",
    "preferred response",
    "likes ",
    "wants ",
)
_CONTENT_AVOID_MARKERS = (
    "not prefer",
    "avoid",
    "dislike",
    "don't",
    "do not",
    "not interested",
    "not be interested",
    "uninterested",
)


def split_content_gold(gold: str) -> tuple[str, str]:
    """内容词通道的句式切分；比 v3 实体通道多收 appreciate/preferred.

    只影响内容词分母，不改变历史 ``split_gold`` 与实体指标。否定优先于
    正向标记，避免 "would not prefer" 同时进入两侧。
    """
    prefer: list[str] = []
    avoid: list[str] = []
    for sentence in _CONTENT_SENTENCE.split(str(gold).strip()):
        lowered = sentence.lower()
        if any(marker in lowered for marker in _CONTENT_AVOID_MARKERS):
            avoid.append(sentence)
        elif any(marker in lowered for marker in _CONTENT_PREFER_MARKERS):
            prefer.append(sentence)
    return " ".join(prefer), " ".join(avoid)

# 只排除 LongMemEval 偏好描述里的元话语；保留 healthy、ocean、quinoa 等
# 可能承载具体偏好的形容词/名词。该表不使用任何答案或检索结果调参。
_DISCOURSE_TERMS = frozenset({
    "acknowledge", "acknowledges", "appreciate", "based", "build", "builds",
    "built", "can", "could", "consider", "considers", "considered",
    "considering", "current", "desire", "desired", "detail", "details",
    "especially", "existing", "example", "examples", "experience",
    "experiences", "focus", "focused", "focusing", "general", "generic",
    "highlight", "highlights", "idea", "ideas", "include", "included",
    "includes", "including", "interest", "interests", "involve", "involved",
    "involves", "involving", "like", "may", "might", "more", "most", "new",
    "offer", "offers", "option", "options", "personalized", "possible",
    "potential", "practical", "prefer", "preferred", "preference",
    "preferences", "previous", "prior", "provide", "provides", "providing",
    "recent", "recommend", "recommendation", "recommendations", "related",
    "relevant", "response", "responses", "specific", "specifically",
    "suggestion", "suggestions", "take", "takes", "taken", "taking", "their",
    "them", "they", "this", "those", "tip", "tips", "user", "upon", "use",
    "used", "uses", "using", "utilize", "utilized", "utilizes", "utilizing",
    "would",
})


def content_terms(text: object) -> set[str]:
    """返回去掉偏好元话语后的实义词集合；空文本得到空集合."""
    return {
        term
        for term in ordered_terms(text)
        if term not in _DISCOURSE_TERMS and len(term) >= 2
    }


def content_overlap(answer: str, gold_text: str) -> dict[str, object]:
    """计算答案对 gold 内容词的词面覆盖；不产生语义 verdict.

    ``recall`` 的分母只包含 gold 中的可抽内容词。分母为 0 时返回 ``None``，
    由汇总层标记为不可判，而不是把缺失信息写成 0 分。
    """
    gold_terms = sorted(content_terms(gold_text))
    answer_terms = content_terms(answer)
    hits = sorted(term for term in gold_terms if term in answer_terms)
    recall = round(len(hits) / len(gold_terms), 4) if gold_terms else None
    return {
        "content_version": RULE_CONTENT_VERSION,
        "content_terms": len(gold_terms),
        "content_hits": hits,
        "content_hit_count": len(hits),
        "content_scorable": bool(gold_terms),
        "content_hit": bool(hits),
        "content_all_terms_hit": bool(gold_terms and len(hits) == len(gold_terms)),
        "content_recall": recall,
    }
