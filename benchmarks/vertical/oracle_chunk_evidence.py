"""gold-session 过滤的 chunk oracle：保持 sparse 检索与证据格式.

与 ``oracle_evidence`` 的整会话前缀不同，本模块先取 top-50 sparse 候选，再用
``answer_session_ids`` 过滤并保留前 5 个 gold chunk，最后仍用 ``hits_evidence``
的 ``[evidence N] + 1200 字符`` 格式。它不可部署，且受 top-50 候选池与既有
packing 影响，因此不是完美片段级 oracle。
"""

from __future__ import annotations

import argparse
import time
from typing import Any

from benchmarks.vertical.answer_replay import load_evidence
from benchmarks.vertical.errors import VerticalDatasetError
from benchmarks.vertical.hits_evidence import write_jsonl
from benchmarks.vertical.lme_ingest import ingest_record
from benchmarks.vertical.longmemeval import (
    SCOPE_PREFIX,
    chunk_sessions,
    load_dataset,
)
from benchmarks.vertical.qa_text import hits_evidence
from dmsa.memory import CodingMemory, SearchPolicy
from dmsa.observability import get_logger, setup_logging

_logger = get_logger("benchmarks.vertical.oracle_chunk_evidence")
ORACLE_CHUNK_ARM = "oracle_gold_chunk_NOT_DEPLOYABLE"


def filtered_gold_hits(
    hits: list[Any],
    mapping: dict[str, str],
    gold_session_ids: set[str],
    *,
    limit: int = 5,
) -> list[Any]:
    """按 chunk->session 映射保留 gold 会话命中，最多 limit 条."""
    result: list[Any] = []
    for hit in hits:
        session_id = mapping.get(str(hit.id))
        if session_id in gold_session_ids:
            result.append(hit)
            if len(result) >= limit:
                break
    return result


def build_row(
    record: dict[str, Any],
    hits: list[Any],
    mapping: dict[str, str],
    *,
    max_chars: int,
    candidate_k: int,
) -> dict[str, Any]:
    """把过滤后的 gold hits 转为可重放证据行."""
    gold_sessions = [str(item) for item in record["answer_session_ids"]]
    selected = filtered_gold_hits(hits, mapping, set(gold_sessions), limit=5)
    gold_answer = record["answer"]
    golds = gold_answer if isinstance(gold_answer, list) else [gold_answer]
    return {
        "question_id": str(record["question_id"]),
        "question_type": record["question_type"],
        "arm": ORACLE_CHUNK_ARM,
        "question": record["question"],
        "gold_answer": [str(item) for item in golds],
        "evidence": hits_evidence(selected, max_chars),
        "ranked_sessions": [
            mapping.get(str(hit.id)) for hit in selected if mapping.get(str(hit.id))
        ],
        "oracle": True,
        "deployable": False,
        "oracle_label_source": "answer_session_ids_filter",
        "candidate_k": candidate_k,
        "candidate_hits": len(hits),
        "gold_chits": len(selected),
    }


def generate(
    records: list[dict[str, Any]],
    sample_ids: set[str],
    *,
    candidate_k: int = 50,
    max_chars: int = 1200,
) -> list[dict[str, Any]]:
    """逐题建内存库、sparse 检索并过滤 gold chunks."""
    output: list[dict[str, Any]] = []
    started = time.time()
    selected_records = [r for r in records if str(r["question_id"]) in sample_ids]
    missing = sample_ids - {str(r["question_id"]) for r in selected_records}
    if missing:
        raise VerticalDatasetError(f"sample ids absent from dataset: {sorted(missing)}")
    for index, record in enumerate(selected_records, start=1):
        scope = f"{SCOPE_PREFIX}-{record['question_id']}"
        memory = CodingMemory(":memory:")
        try:
            ingest_record(memory, scope, record, chronological=True)
            mapping = chunk_sessions(memory, scope)
            hits = memory.search(
                record["question"],
                scope,
                candidate_k,
                policy=SearchPolicy(dense_weight=0.0),
            )
            output.append(
                build_row(record, hits, mapping, max_chars=max_chars, candidate_k=candidate_k)
            )
        finally:
            memory.close()
        if index % 10 == 0 or index == len(selected_records):
            _logger.info(
                "oracle chunk progress",
                done=index,
                total=len(selected_records),
                seconds=round(time.time() - started, 1),
            )
    return output


def main() -> int:
    """CLI：生成 120 题或指定样本的 gold-filtered chunk 证据."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", required=True)
    parser.add_argument("--sample-evidence", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--candidate-k", type=int, default=50)
    parser.add_argument("--max-chars", type=int, default=1200)
    args = parser.parse_args()
    setup_logging(level="INFO", fmt="text")
    sample = load_evidence(args.sample_evidence)
    ids = {str(row["question_id"]) for row in sample}
    rows = generate(
        load_dataset(args.dataset),
        ids,
        candidate_k=args.candidate_k,
        max_chars=args.max_chars,
    )
    write_jsonl(rows, args.output)
    _logger.info("oracle chunk evidence written", rows=len(rows), output=args.output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
