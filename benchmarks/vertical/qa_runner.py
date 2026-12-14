"""问答臂的证据获取、弃答判定与结果构造.

从 ``qa.py`` 拆出执行细节；写入变体映射由 ``qa_config`` 提供。
"""

from __future__ import annotations

from typing import Any

from benchmarks.vertical.gate import (
    DEFAULT_MIN_HITS,
    should_abstain,
    should_abstain_by_hits,
)
from benchmarks.vertical.longmemeval import rank_sessions, recency_sessions
from benchmarks.vertical.qa_config import PREFERENCE_TYPE, parse_arm, variant_for_arm
from benchmarks.vertical.qa_text import (
    SYSTEM_PROMPT,
    ask_ollama,
    build_prompt,
    extract_answer,
    hits_evidence,
    score_answer,
    sessions_evidence,
)
from benchmarks.vertical.scoring import (
    embedding_score,
    judge_score,
    preference_needs_judge,
    rule_confident_verdict,
    rule_score,
)
from dmsa.memory import CodingMemory, SearchPolicy


def _preference_block(
    answer_text: str,
    gold: str,
    question: str,
    *,
    embedder: Any,
    use_judge: bool,
    ollama_url: str,
    model: str,
) -> dict[str, Any]:
    """偏好题三级判分：规则 → embedding → judge（未标定）."""
    block: dict[str, Any] = {"rule": rule_score(answer_text, gold)}
    if embedder is not None:
        block["embedding_similarity"] = embedding_score(embedder, answer_text, gold)
    if use_judge and preference_needs_judge(block["rule"]):

        def call(system: str, user: str) -> str:
            return str(ask_ollama(ollama_url, model, user, system=system)["answer"])

        block["judge"] = judge_score(call, question, gold, answer_text)
        block["judge"]["verdict_source"] = "judge"
    elif use_judge:
        block["judge"] = {
            "verdict": rule_confident_verdict(block["rule"]) or "UNRELATED",
            "raw": "",
            "verified": False,
            "verdict_source": "rule",
        }
        block["judge_skipped"] = True
        block["skip_reason"] = "rule_confident"
    return block


def run_arm(
    arm: str,
    record: dict[str, Any],
    memories: dict[str, CodingMemory],
    mappings: dict[str, dict[str, str]],
    scope: str,
    gold_sessions: set[str],
    golds: list[str],
    *,
    top_k: int,
    max_chars: int,
    ollama_url: str,
    model: str,
    gate_min_coverage: float,
    gate_min_hits: int = DEFAULT_MIN_HITS,
    embedder: Any = None,
    use_judge: bool = False,
    keep_evidence: bool = False,
    dense_available: bool = False,
    chronological_hits_fn: Any = None,
    embed_system_in_prompt: bool = False,
    send_system_role: bool = True,
) -> dict[str, Any]:
    """执行单个臂：取证据 →（可选）弃答门 → 问答 → 判分."""
    base_arm, threshold_override = parse_arm(arm)
    hits: Any = None
    if base_arm == "no_memory":
        evidence, ranked = "", []
    elif base_arm == "recency_evidence":
        ranked = recency_sessions(record, top_k)
        evidence = sessions_evidence(record, ranked, max_chars)
    else:
        variant = variant_for_arm(base_arm)
        memory = memories[variant]
        if base_arm in ("hybrid_evidence", "hybrid_evidence_gated"):
            hits = memory.search(record["question"], scope, top_k)
        else:
            policy = (
                SearchPolicy(dense_weight=0.0)
                if dense_available and variant == "plain"
                else None
            )
            hits = memory.search(record["question"], scope, top_k, policy=policy)
        ranked = rank_sessions(hits, mappings[variant])
        prompt_hits = (
            chronological_hits_fn(hits, record, mappings[variant])
            if base_arm.endswith("_sorted") and chronological_hits_fn is not None
            else hits
        )
        evidence = hits_evidence(prompt_hits, max_chars)
    abstained = False
    coverage: float | None = None
    hit_count: int | None = None
    if base_arm.endswith("_gated_hits"):
        abstained, hit_count = should_abstain_by_hits(hits or [], min_hits=gate_min_hits)
    elif base_arm.endswith("_gated"):
        threshold = (
            threshold_override if threshold_override is not None else gate_min_coverage
        )
        abstained, coverage = should_abstain(
            record["question"], evidence, min_coverage=threshold
        )
    if abstained:
        answer, raw, seconds, prompt_tokens, eval_tokens = "UNKNOWN", "", 0.0, 0, 0
    else:
        embedded_system = SYSTEM_PROMPT if embed_system_in_prompt else None
        chat_system = SYSTEM_PROMPT if send_system_role else None
        call = ask_ollama(
            ollama_url,
            model,
            build_prompt(record["question"], evidence, embedded_system),
            system=chat_system,
        )
        answer = extract_answer(call["answer"])
        raw = call["answer"]
        seconds = call["seconds"]
        prompt_tokens = call["prompt_tokens"]
        eval_tokens = call["eval_tokens"]
    result: dict[str, Any] = {
        "answer": answer,
        "answer_raw": raw,
        "abstained": abstained,
        "coverage": coverage,
        "hit_count": hit_count,
        "seconds": seconds,
        "prompt_tokens": prompt_tokens,
        "eval_tokens": eval_tokens,
        "evidence_chars": len(evidence),
        "evidence_recall": bool(set(ranked) & gold_sessions),
        **score_answer(answer, golds),
    }
    if record["question_type"] == PREFERENCE_TYPE:
        preference_answer = raw if not abstained else answer
        result["preference"] = _preference_block(
            preference_answer,
            golds[0] if golds else "",
            record["question"],
            embedder=embedder,
            use_judge=use_judge,
            ollama_url=ollama_url,
            model=model,
        )
        result["preference"]["answer_field"] = "answer_raw" if not abstained else "answer"
    if keep_evidence:
        result["evidence_text"] = evidence
    return result
