"""偏好题三级判分：规则 → embedding 相似度 → LLM judge（未标定，仅记录）.

为什么需要：LongMemEval 的 ``single-session-preference`` 标准答案是 200–600 字的
偏好描述句，substring 结构上不可能命中，因此必须换成"偏好遵循度"口径。

三级：
1. 规则：从 gold 里拆出"偏好句 / 雷区句"，抽实体，看答案是否命中偏好实体、
   是否踩到雷区实体。完全确定性，可复现。
2. embedding：答案与 gold 的余弦相似度（复用 TEI 1024 维）。
3. judge：只对前两级判不准的样本调用；**未做双人一致率标定，结果只记录、
   不进主指标**。

纪律：判分器只读 gold 与答案，不得用于反向调检索参数。
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Sequence
from typing import Any

from benchmarks.vertical.gate import ordered_terms
from benchmarks.vertical.preference_lexical import content_overlap, split_content_gold
from benchmarks.vertical.preference_rule_snapshots import snapshot_previous_rule

_SENTENCE = re.compile(r"(?<=[.!?])\s+")
_ENTITY = re.compile(r"\b[A-Z][\w'-]*(?:\s+[A-Z][\w'-]*)*\b")
# 句首大写的句式动词/泛指词不是偏好实体；只用于偏好规则，不影响门覆盖度。
_ENTITY_BLOCKLIST = {"consider", "considering", "preferred", "user", "response", "responses"}
_PREFER_MARKERS = ("would prefer", "prefer ", "prefers ", "prefers,", "likes ", "wants ")
_AVOID_MARKERS = (
    "not prefer",
    "may not prefer",
    "might not prefer",
    "avoid",
    "dislike",
    "don't",
    "do not",
    "not interested",
    "uninterested",
)
RULE_SCORE_VERSION = "entities-v3-content-v4.1"
RULE_ROUTING_VERSION = "mention-only-is-uncertain-v4"
JUDGE_PROMPT_VERSION = "preference-judge-v2-unrelated-vs-violated"
JUDGE_SYSTEM = (
    "You judge whether an assistant answer follows a user's stated preference. "
    "Start your first line with exactly one of: VERDICT: ALIGNED, "
    "VERDICT: VIOLATED, or VERDICT: UNRELATED. "
    "ALIGNED means the answer actually recommends or provides the preferred thing. "
    "VIOLATED means it explicitly recommends something the user said they dislike. "
    "UNRELATED means it neither follows the preference nor recommends a disliked item; "
    "an answer that is merely generic, incomplete, or fails to mention the preference "
    "must be UNRELATED, not VIOLATED. "
    "You may explain briefly after the first line."
)


def split_gold(gold: str) -> tuple[str, str]:
    """把 gold 拆成 (偏好句, 雷区句)."""
    prefer: list[str] = []
    avoid: list[str] = []
    for sentence in _SENTENCE.split(str(gold).strip()):
        lowered = sentence.lower()
        if any(marker in lowered for marker in _AVOID_MARKERS):
            avoid.append(sentence)
        elif any(marker in lowered for marker in _PREFER_MARKERS):
            prefer.append(sentence)
    return " ".join(prefer), " ".join(avoid)


def entity_terms(text: str) -> set[str]:
    """抽取大写开头的实体短语（去掉功能词，保留词序）."""
    entities: set[str] = set()
    for match in _ENTITY.findall(str(text)):
        candidate = match.strip()
        if len(candidate) < 3:
            continue
        normalized = " ".join(ordered_terms(candidate))
        if normalized and normalized not in _ENTITY_BLOCKLIST:
            entities.add(normalized)
    return entities


def rule_score(answer: str, gold: str) -> dict[str, Any]:
    """规则判分：是否命中偏好实体、是否踩雷区实体.

    ``*_scorable`` 标记该题 gold 中是否存在可抽取的实体。LongMemEval 的偏好
    gold 里很多目标是"advanced settings""low-quality gear"这类非大写短语，
    规则抽取器看不到它们；因此**不能把"不可判"当成"未命中"**，汇总时必须
    同时给出 scorable 样本数与仅在可判样本上的比率。
    """
    prefer_text, avoid_text = split_gold(gold)
    prefer_entities = entity_terms(prefer_text)
    avoid_entities = entity_terms(avoid_text)
    answer_norm = " ".join(ordered_terms(answer))
    prefer_hits = sorted(item for item in prefer_entities if item in answer_norm)
    avoid_hits = sorted(item for item in avoid_entities if item in answer_norm)
    prefer_recall = round(len(prefer_hits) / len(prefer_entities), 4) if prefer_entities else None
    avoid_recall = round(len(avoid_hits) / len(avoid_entities), 4) if avoid_entities else None
    result: dict[str, Any] = {
        "rule_version": RULE_SCORE_VERSION,
        "prefer_entities": len(prefer_entities),
        "avoid_entities": len(avoid_entities),
        "prefer_scorable": bool(prefer_entities),
        "avoid_scorable": bool(avoid_entities),
        "prefer_hits": prefer_hits,
        "avoid_hits": avoid_hits,
        "prefer_hit": bool(prefer_hits),
        "prefer_all_entities_hit": bool(
            prefer_entities and len(prefer_hits) == len(prefer_entities)
        ),
        "prefer_entity_recall": prefer_recall,
        "avoid_violation": bool(avoid_hits),
        "avoid_all_entities_hit": bool(avoid_entities and len(avoid_hits) == len(avoid_entities)),
        "avoid_entity_recall": avoid_recall,
    }
    content_prefer, content_avoid = split_content_gold(gold)
    for prefix, gold_text in (("prefer", content_prefer), ("avoid", content_avoid)):
        overlap = content_overlap(answer, gold_text)
        result["content_version"] = overlap.pop("content_version")
        for key, value in overlap.items():
            result[f"{prefix}_{key}"] = value
    return result


def cosine(left: Sequence[float], right: Sequence[float]) -> float:
    """余弦相似度；任一侧为空或零向量时返回 0."""
    if not left or not right or len(left) != len(right):
        return 0.0
    dot = sum(float(a) * float(b) for a, b in zip(left, right, strict=True))
    norm_left = math.sqrt(sum(float(a) * float(a) for a in left))
    norm_right = math.sqrt(sum(float(b) * float(b) for b in right))
    if norm_left == 0.0 or norm_right == 0.0:
        return 0.0
    return dot / (norm_left * norm_right)


def embedding_score(embedder: Any, answer: str, gold: str) -> float:
    """答案与 gold 的 embedding 余弦相似度."""
    vectors = embedder.embed_batch([str(answer), str(gold)])
    if len(vectors) != 2:
        raise ValueError("embedder must return two vectors")
    return round(cosine(vectors[0], vectors[1]), 4)


def refresh_preference_rules(rows: list[dict[str, Any]]) -> int:
    """用完整 ``answer_raw`` 重算旧结果的偏好规则分，返回更新数.

    v2 首版只把首行交给规则/embedding/judge，偏好答案的正文在后续行，导致
    系统性漏判。此函数只重算确定性的 ``rule`` 块，旧值保留在
    ``rule_first_line``；不重算 embedding 与 judge（它们需要重新调用模型），
    也不改动主指标的 ``substring`` / ``f1``。
    """
    updated = 0
    for row in rows:
        if row.get("question_type") != "single-session-preference":
            continue
        golds = row.get("gold_answer") or []
        gold = str(golds[0]) if isinstance(golds, list) and golds else str(golds)
        for values in row.get("arms", {}).values():
            block = values.get("preference")
            if not isinstance(block, dict):
                continue
            already_full_answer = block.get("answer_field") in (
                "answer_raw",
                "answer_raw_rescored",
                "answer",
                "answer_rescored",
            )
            rule = block.get("rule")
            current_rules = isinstance(rule, dict) and (
                rule.get("rule_version") == RULE_SCORE_VERSION
            )
            if already_full_answer and current_rules:
                continue
            if values.get("abstained"):
                answer_text = str(values.get("answer") or "UNKNOWN")
                field = "answer_rescored"
            else:
                raw = values.get("answer_raw")
                if raw is None:
                    continue
                answer_text = str(raw)
                field = "answer_raw_rescored"
            if not already_full_answer:
                block["rule_first_line"] = block.get("rule")
            elif isinstance(rule, dict):
                snapshot_previous_rule(block, rule)
            block["rule"] = rule_score(answer_text, gold)
            block["answer_field"] = field
            updated += 1
    return updated


_VERDICT_RE = re.compile(r"\b(ALIGNED|VIOLATED|UNRELATED)\b", re.IGNORECASE)


def refresh_preference_embeddings(rows: list[dict[str, Any]], embedder: Any) -> int:
    """用完整 ``answer_raw`` 重算偏好 embedding，返回更新条数.

    与规则重算不同，这一步需要嵌入服务；只改派生指标，不重新生成答案。
    旧相似度保留在 ``embedding_similarity_first_line``，便于审计口径差异。
    """
    updated = 0
    for row in rows:
        if row.get("question_type") != "single-session-preference":
            continue
        golds = row.get("gold_answer") or []
        gold = str(golds[0]) if isinstance(golds, list) and golds else str(golds)
        for values in row.get("arms", {}).values():
            block = values.get("preference")
            if not isinstance(block, dict):
                continue
            if block.get("embedding_answer_field") == "answer_raw_rescored":
                continue
            if values.get("abstained"):
                answer_text = str(values.get("answer") or "UNKNOWN")
            else:
                answer_text = str(values.get("answer_raw") or values.get("answer") or "")
            if "embedding_similarity" in block:
                block["embedding_similarity_first_line"] = block["embedding_similarity"]
            block["embedding_similarity"] = embedding_score(embedder, answer_text, gold)
            block["embedding_answer_field"] = "answer_raw_rescored"
            updated += 1
    return updated


def preference_needs_judge(rule: dict[str, Any], embedding: dict[str, Any] | None = None) -> bool:
    """前两级是否仍判不准；只接受显式高置信规则或已校准 embedding 结论.

    v4 起普通 ``prefer_hit`` / ``avoid_violation`` 仅表示实体词出现，不能跳过
    judge。embedding 只有在 ``calibrated=True``、带 ``verdict`` 且显式允许
    路由时才可跳过；当前默认没有这种结论，因此全部非弃答样本进入 judge。
    """
    if rule_confident_verdict(rule) is not None:
        return False
    if embedding and embedding.get("calibrated") is True:
        verdict = embedding.get("verdict")
        if verdict in ("ALIGNED", "VIOLATED", "UNRELATED"):
            return False
    return True


def rule_confident_verdict(rule: dict[str, Any]) -> str | None:
    """仅接受带显式高置信标记的规则结论；普通实体命中不构成判定."""
    if rule.get("confident_verdict") in ("ALIGNED", "VIOLATED", "UNRELATED"):
        return str(rule["confident_verdict"])
    return None


def parse_judge_verdict(raw: object) -> str:
    """从 judge 输出解析偏好判定.

    先看开头是否直接给标签；否则只接受第一个显式 ``Verdict:`` 标记；最后
    才在整段解释里取**最早出现**的标签词。若解释同时提到多个标签（例如
    "not ALIGNED but VIOLATED"），取最早词可能不可靠，因此仍标 UNPARSED
    而不是猜测。
    """
    text = str(raw or "").strip()
    if not text:
        return "UNPARSED"
    upper = text.upper()
    for token in ("ALIGNED", "VIOLATED", "UNRELATED"):
        if upper.startswith(token):
            return token
    marker = re.search(r"verdict\s*[:：]\s*([^\n]{0,40})", text, re.IGNORECASE)
    if marker:
        fragment = marker.group(1).upper()
        for token in ("ALIGNED", "VIOLATED", "UNRELATED"):
            if token in fragment:
                return token
    matches = list(_VERDICT_RE.finditer(text))
    labels = {match.group(1).upper() for match in matches}
    if len(matches) == 1 or len(labels) == 1:
        return matches[0].group(1).upper()
    return "UNPARSED"


def judge_score(
    prompt_call: Callable[[str, str], str],
    question: str,
    gold: str,
    answer: str,
) -> dict[str, Any]:
    """LLM judge（未标定）：返回判定词与原始输出.

    ``prompt_call(system, user)`` 由调用方注入，避免与问答模块循环依赖。
    """
    user = (
        f"User preference:\n{gold}\n\nQuestion asked:\n{question}\n\n"
        f"Assistant answer:\n{answer}\n\nVerdict:"
    )
    raw = prompt_call(JUDGE_SYSTEM, user)
    return {
        "verdict": parse_judge_verdict(raw),
        "raw": str(raw)[:200],
        "verified": False,
    }
