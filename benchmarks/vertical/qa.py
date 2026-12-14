"""LongMemEval 端到端问答评测（本地 Ollama 模型 + DMSA 检索证据）.

流程：把每题 haystack 会话写入 DMSA → 按臂取证据 → 让本地模型只依据证据作答 →
用确定性的 substring / token-F1 与 gold answer 比对；偏好题额外走三级判分。

臂：
- ``no_memory``：只给问题，不给任何历史。
- ``sparse_evidence``：给 DMSA 稀疏检索的 top-k 证据切片（写入不带日期）。
- ``sparse_evidence_dated``：同上，但写入时补会话日期，让证据自带时间坐标。
- ``sparse_evidence_gated``：在 dated 基础上加弃答门，证据与问题无关就不调模型。
- ``recency_evidence``：给最近 k 个会话的原文，作为零检索成本基线。

文本与 Ollama 辅助函数在 ``qa_text.py``，此处重新导出以保持既有导入兼容。

边界声明：判分是确定性代理指标，不是 LongMemEval 官方 LLM judge；``official_score``
恒为 ``None``。
"""

from __future__ import annotations

import time
from typing import Any

from benchmarks.vertical.gate import DEFAULT_MIN_COVERAGE, DEFAULT_MIN_HITS
from benchmarks.vertical.longmemeval import (
    SCOPE_PREFIX,
    chunk_sessions,
    ingest_record,
    parse_day,
)
from benchmarks.vertical.qa_config import (
    DATED_ARMS,
    PREFERENCE_TYPE,
    QA_ARMS,
    parse_arm,
    variant_for_arm,
    variants_for,
)
from benchmarks.vertical.qa_runner import run_arm
from benchmarks.vertical.qa_text import (
    DEFAULT_MODEL,
    DEFAULT_OLLAMA_URL,
    SYSTEM_PROMPT,
    ask_ollama,
    build_prompt,
    extract_answer,
    hits_evidence,
    normalize,
    score_answer,
    sessions_evidence,
    token_f1,
)
from dmsa.memory import CodingMemory
from dmsa.memory.coding.models import Embedder
from dmsa.observability import get_logger

_logger = get_logger("benchmarks.vertical.qa")

__all__ = [
    "DATED_ARMS",
    "DEFAULT_MIN_COVERAGE",
    "DEFAULT_MIN_HITS",
    "DEFAULT_MODEL",
    "DEFAULT_OLLAMA_URL",
    "PREFERENCE_TYPE",
    "QA_ARMS",
    "SYSTEM_PROMPT",
    "ask_ollama",
    "build_prompt",
    "chronological_hits",
    "evaluate_record",
    "extract_answer",
    "hits_evidence",
    "normalize",
    "parse_arm",
    "score_answer",
    "sessions_evidence",
    "token_f1",
    "variant_for_arm",
    "variants_for",
]


def chronological_hits(
    hits: Any,
    record: dict[str, Any],
    mapping: dict[str, str],
) -> list[Any]:
    """按会话日期升序重排命中（只影响提示顺序，不改变召回集合）.

    检索默认按相关度排序，模型要自己判断先后；重排后时间顺序直接体现在证据
    排列上，用于验证"时间坐标"是否还需要"时间顺序"配合。
    """
    dates = {
        str(session_id): parse_day(record["haystack_dates"][index])
        for index, session_id in enumerate(record["haystack_session_ids"])
    }

    def sort_key(item: tuple[int, Any]) -> tuple[int, tuple[int, int, int, int, int], int]:
        index, hit = item
        day = dates.get(mapping.get(str(hit.id), "")) or (0, 0, 0, 0, 0)
        return (0 if day != (0, 0, 0, 0, 0) else 1, day, index)

    return [hit for _, hit in sorted(enumerate(hits), key=sort_key)]


def evaluate_record(
    record: dict[str, Any],
    *,
    arms: tuple[str, ...],
    top_k: int,
    max_chars: int,
    ollama_url: str,
    model: str,
    chronological: bool = True,
    gate_min_coverage: float = DEFAULT_MIN_COVERAGE,
    gate_min_hits: int = DEFAULT_MIN_HITS,
    preference_embedder: Any = None,
    retrieval_embedder: Embedder | None = None,
    use_judge: bool = False,
    keep_evidence: bool = False,
    embed_system_in_prompt: bool = False,
    send_system_role: bool = True,
) -> dict[str, Any]:
    """单题端到端评测：按变体写入 → 逐臂取证据 → 问答 → 判分.

    ``retrieval_embedder`` 只供 ``hybrid_evidence`` 的稠密通道使用；偏好题的
    ``preference_embedder`` 是另一个独立用途，两者可以不同模型/维度。
    """
    unknown = [arm for arm in arms if parse_arm(arm)[0] not in QA_ARMS]
    if unknown:
        raise ValueError(f"unknown arms: {unknown}")
    base_arms = tuple(parse_arm(arm)[0] for arm in arms)
    if any(arm in ("hybrid_evidence", "hybrid_evidence_gated") for arm in base_arms) and (
        retrieval_embedder is None
    ):
        raise ValueError("hybrid_evidence requires retrieval_embedder")
    scope = f"{SCOPE_PREFIX}-{record['question_id']}"
    raw_gold = record["answer"]
    golds = [str(item) for item in (raw_gold if isinstance(raw_gold, list) else [raw_gold])]
    gold_sessions = {str(item) for item in record["answer_session_ids"]}
    variants = variants_for(base_arms)
    memories = {
        name: CodingMemory(":memory:", embedder=retrieval_embedder if name == "plain" else None)
        for name in variants
    }
    try:
        ingest: dict[str, Any] = {}
        for name, memory in memories.items():
            started = time.perf_counter()
            info = ingest_record(
                memory,
                scope,
                record,
                chronological=chronological,
                date_prefix=name in ("dated", "dated_sequence"),
                sequence_prefix=name in ("sequence", "dated_sequence"),
            )
            info["ingest_ms"] = round((time.perf_counter() - started) * 1000, 2)
            info["n_chunks"] = len(chunk_sessions(memory, scope))
            ingest[name] = info
        mappings = {name: chunk_sessions(memory, scope) for name, memory in memories.items()}
        row: dict[str, Any] = {
            "question_id": record["question_id"],
            "question_type": record["question_type"],
            "question": record["question"],
            "gold_answer": golds,
            "n_sessions": len(record["haystack_session_ids"]),
            "variants": ingest,
            "arms": {},
        }
        for arm in arms:
            row["arms"][arm] = run_arm(
                arm,
                record,
                memories,
                mappings,
                scope,
                gold_sessions,
                golds,
                top_k=top_k,
                max_chars=max_chars,
                ollama_url=ollama_url,
                model=model,
                gate_min_coverage=gate_min_coverage,
                gate_min_hits=gate_min_hits,
                embedder=preference_embedder,
                use_judge=use_judge,
                keep_evidence=keep_evidence,
                dense_available=retrieval_embedder is not None,
                chronological_hits_fn=chronological_hits,
                embed_system_in_prompt=embed_system_in_prompt,
                send_system_role=send_system_role,
            )
        return row
    finally:
        for memory in memories.values():
            memory.close()

