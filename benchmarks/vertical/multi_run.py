"""多数据集端到端问答执行器（复用 LongMemEval 的写入与检索管线）.

与 ``benchmarks.vertical.qa`` 的关系：那套是 LongMemEval 专用实现，本模块只**复用**
它的写入（``ingest_record``）、切片映射、检索与 recency 基线，以及模型调用与证据拼装
函数，不改动其任何默认行为；新增能力只有三点：

1. 选择题（PersonaMem 等）：提示里带选项，主口径是选项字母精确匹配；
2. CJK 判分：中文数据用 ``benchmarks.vertical.cjk`` 的归一化与弃答覆盖度；
3. 通用 judge：对非选择题的已作答题调用本地模型判"是否与参考答案等价"（未标定）。

边界声明：所有指标都是本地代理口径，``official_score`` 恒为 ``None``。
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable
from typing import Any

from benchmarks.vertical import cjk
from benchmarks.vertical.errors import VerticalDatasetError
from benchmarks.vertical.external_backends import EXTERNAL_ARMS
from benchmarks.vertical.external_run import ExternalRunner, run_external_arm
from benchmarks.vertical.gate import DEFAULT_MIN_COVERAGE, should_abstain
from benchmarks.vertical.longmemeval import (
    chunk_sessions,
    ingest_record,
    rank_sessions,
    recency_sessions,
)
from benchmarks.vertical.qa import (
    QA_ARMS,
    ask_ollama,
    extract_answer,
    hits_evidence,
    score_answer,
    sessions_evidence,
    variant_for_arm,
    variants_for,
)
from benchmarks.vertical.qa_judge import judge_answer
from benchmarks.vertical.travel_metrics import compute_travel_metrics
from dmsa.memory import CodingMemory
from dmsa.observability import get_logger

_logger = get_logger("benchmarks.vertical.multi_run")

AskCall = Callable[..., dict[str, Any]]
PromptCall = Callable[[str, str], str]
MCQ_SYSTEM = (
    "You answer multiple-choice questions using only the provided conversation excerpts. "
    "If the excerpts do not contain the answer, reply exactly: UNKNOWN. "
    "Reply with exactly one option letter in parentheses, such as (a), and nothing else."
)
_OPTION_RE = re.compile(r"\(([a-zA-Z])\)")


def build_prompt(question: str, evidence: str, options: list[str] | None = None) -> str:
    """组装用户提示；``options`` 给定时追加选项段."""
    head = f"Excerpts:\n{evidence}\n\n" if evidence else ""
    if not options:
        return f"{head}Question: {question}\nAnswer:"
    joined = "\n".join(options)
    return f"{head}Question: {question}\nOptions:\n{joined}\nAnswer:"


def parse_option(answer: str) -> str:
    """从模型输出里取选项字母（小写）；取不到返回空串."""
    match = _OPTION_RE.search(str(answer))
    if match:
        return match.group(1).lower()
    text = str(answer).strip().lower()
    return text[0] if text[:1] in {"a", "b", "c", "d"} else ""


def _judge_call(ask: AskCall, ollama_url: str, model: str) -> PromptCall:
    """把 ``ask`` 包成 ``prompt_call(system, user) -> str``."""

    def call(system: str, user: str) -> str:
        return str(ask(ollama_url, model, user, system=system)["answer"])

    return call


def _run_arm(
    arm: str,
    record: dict[str, Any],
    memories: dict[str, CodingMemory],
    mappings: dict[str, dict[str, str]],
    scope: str,
    *,
    top_k: int,
    max_chars: int,
    ollama_url: str,
    model: str,
    gate_min_coverage: float,
    use_judge: bool,
    use_cjk: bool,
    keep_evidence: bool,
    ask: AskCall,
) -> dict[str, Any]:
    """执行单个臂：取证据 →（可选）弃答门 → 问答 → 判分."""
    golds = [str(item) for item in record.get("_golds", [])]
    gold_sessions = {str(item) for item in record.get("answer_session_ids", [])}
    options = record.get("options") if isinstance(record.get("options"), list) else None
    if arm == "no_memory":
        evidence, ranked = "", []
        hits: Any = []
    elif arm == "recency_evidence":
        ranked = recency_sessions(record, top_k)
        evidence = sessions_evidence(record, ranked, max_chars)
        hits = []
    else:
        variant = variant_for_arm(arm)
        hits = memories[variant].search(record["question"], scope, top_k)
        evidence = hits_evidence(hits, max_chars)
        ranked = rank_sessions(hits, mappings[variant])
    abstained = False
    coverage: float | None = None
    if arm.endswith("_gated"):
        gate = cjk.should_abstain if use_cjk else should_abstain
        abstained, coverage = gate(
            record["question"], evidence, min_coverage=gate_min_coverage
        )
    if abstained:
        answer, raw, seconds, prompt_tokens, eval_tokens = "UNKNOWN", "", 0.0, 0, 0
    else:
        extra = {"system": MCQ_SYSTEM} if options else {}
        call = ask(
            ollama_url,
            model,
            build_prompt(str(record["question"]), evidence, options),
            **extra,
        )
        answer = extract_answer(str(call["answer"]))
        raw = str(call["answer"])
        seconds = float(call["seconds"])
        prompt_tokens = call["prompt_tokens"]
        eval_tokens = call["eval_tokens"]
    scoring = cjk.score_answer if use_cjk else score_answer
    result: dict[str, Any] = {
        "answer": answer,
        "answer_raw": raw,
        "abstained": abstained,
        "coverage": coverage,
        "seconds": seconds,
        "prompt_tokens": prompt_tokens,
        "eval_tokens": eval_tokens,
        "evidence_chars": len(evidence),
        "evidence_recall": bool(set(ranked) & gold_sessions) if gold_sessions else None,
        **scoring(answer, golds),
    }
    if options:
        predicted = parse_option(answer)
        gold_letter = str(record.get("mcq_answer") or "")
        result["mcq"] = {
            "predicted": predicted,
            "gold": gold_letter,
            "correct": bool(predicted) and predicted == gold_letter,
        }
    elif use_judge:
        started = time.time()
        result["judge"] = judge_answer(
            _judge_call(ask, ollama_url, model), str(record["question"]), golds, answer
        )
        result["judge_seconds"] = round(time.time() - started, 2)
    if keep_evidence:
        result["evidence_text"] = evidence
    travel = record.get("travel")
    if isinstance(travel, dict):
        result.update(compute_travel_metrics(travel, list(hits or []), answer))
    return result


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
    use_judge: bool = False,
    use_cjk: bool = False,
    keep_evidence: bool = False,
    ask: AskCall = ask_ollama,
    external: ExternalRunner | None = None,
) -> dict[str, Any]:
    """单题端到端评测：写入 → 逐臂取证据 → 问答 → 判分.

    外部后端臂（``mem0`` / ``memobase``）由 ``external`` 驱动，写入与检索走后端
    自己的接口；其余环节与 DMSA 臂完全相同。
    """
    unknown = [arm for arm in arms if arm not in QA_ARMS and arm not in EXTERNAL_ARMS]
    if unknown:
        raise VerticalDatasetError(f"unknown arms: {unknown}")
    if external is None and any(arm in EXTERNAL_ARMS for arm in arms):
        raise VerticalDatasetError("external arms require an ExternalRunner")
    dmsa_arms = tuple(arm for arm in arms if arm in QA_ARMS)
    scope = f"mq-{record['question_id']}"
    raw_gold = record.get("answer")
    golds = [str(item) for item in (raw_gold if isinstance(raw_gold, list) else [raw_gold])]
    record = {**record, "_golds": golds}
    variants = variants_for(dmsa_arms)
    memories = {name: CodingMemory(":memory:") for name in variants}
    try:
        infos: dict[str, Any] = {}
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
            infos[name] = info
        mappings = {name: chunk_sessions(memory, scope) for name, memory in memories.items()}
        row: dict[str, Any] = {
            "question_id": record["question_id"],
            "question_type": record["question_type"],
            "question": record["question"],
            "gold_answer": golds,
            "n_sessions": len(record["haystack_session_ids"]),
            "has_session_gold": bool(record.get("answer_session_ids")),
            "variants": infos,
            "arms": {},
        }
        for arm in arms:
            if arm in EXTERNAL_ARMS:
                if external is None:  # pragma: no cover - 上面已校验
                    raise VerticalDatasetError("external arms require an ExternalRunner")
                row["arms"][arm] = run_external_arm(
                    external,
                    arm,
                    record,
                    top_k=top_k,
                    max_chars=max_chars,
                    ollama_url=ollama_url,
                    model=model,
                    use_cjk=use_cjk,
                    keep_evidence=keep_evidence,
                    ask=ask,
                )
                continue
            row["arms"][arm] = _run_arm(
                arm,
                record,
                memories,
                mappings,
                scope,
                top_k=top_k,
                max_chars=max_chars,
                ollama_url=ollama_url,
                model=model,
                gate_min_coverage=gate_min_coverage,
                use_judge=use_judge,
                use_cjk=use_cjk,
                keep_evidence=keep_evidence,
                ask=ask,
            )
        return row
    finally:
        for memory in memories.values():
            memory.close()
