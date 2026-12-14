"""构造 gold-session oracle 上下文，估计“选对会话”后的回答上限.

严格边界：这里使用 ``answer_session_ids``，生产检索器无法获得，因此产物必须
标记 ``oracle`` / ``NOT_DEPLOYABLE``。它不是完美片段级 oracle：会话全文仍按
预算截断，且多 gold 会话要平分总内容预算。证据格式接近 recency 基线，不声称
与 sparse top-5 的 chunk 文本完全同形。
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

from benchmarks.vertical.answer_replay import load_evidence
from benchmarks.vertical.errors import VerticalDatasetError, VerticalEvalError
from benchmarks.vertical.hits_evidence import write_jsonl
from benchmarks.vertical.longmemeval import load_dataset
from dmsa.observability import get_logger, setup_logging

_logger = get_logger("benchmarks.vertical.oracle_evidence")
ORACLE_ARM = "oracle_gold_session_NOT_DEPLOYABLE"
DEFAULT_MAX_CHARS = 1200
DEFAULT_TOTAL_CONTENT_CHARS = 6000


def oracle_session_evidence(
    record: dict[str, Any],
    session_ids: list[str],
    *,
    max_chars: int = DEFAULT_MAX_CHARS,
    total_content_chars: int = DEFAULT_TOTAL_CONTENT_CHARS,
) -> str:
    """渲染全部 gold 会话；单会话与总内容预算同时受限."""
    if not session_ids:
        raise VerticalDatasetError("oracle requires at least one answer_session_id")
    if max_chars <= 0 or total_content_chars <= 0:
        raise VerticalEvalError("character budgets must be positive")
    lookup = {
        str(sid): record["haystack_sessions"][index]
        for index, sid in enumerate(record["haystack_session_ids"])
    }
    missing = [sid for sid in session_ids if sid not in lookup]
    if missing:
        raise VerticalDatasetError(f"gold session ids absent from haystack: {missing}")
    per_session = min(max_chars, total_content_chars // len(session_ids))
    blocks: list[str] = []
    for index, sid in enumerate(session_ids, start=1):
        turns = lookup[sid]
        lines = [
            f"{turn.get('role', 'user')}: {str(turn.get('content', '')).strip()}"
            for turn in turns
            if isinstance(turn, dict) and str(turn.get("content", "")).strip()
        ]
        content = "\n".join(lines)[:per_session]
        blocks.append(f"[evidence {index}] session={sid}\n{content}")
    return "\n\n".join(blocks)


def build_rows(
    records: list[dict[str, Any]],
    sample_rows: list[dict[str, Any]],
    *,
    max_chars: int = DEFAULT_MAX_CHARS,
    total_content_chars: int = DEFAULT_TOTAL_CONTENT_CHARS,
) -> list[dict[str, Any]]:
    """按样本 question_id 生成 oracle JSONL；缺失题目或 gold 直接报错."""
    wanted = {str(row["question_id"]) for row in sample_rows}
    by_id = {str(record["question_id"]): record for record in records}
    missing = sorted(wanted - set(by_id))
    if missing:
        raise VerticalDatasetError(f"sample question ids absent from dataset: {missing}")
    output: list[dict[str, Any]] = []
    for question_id in sorted(wanted):
        record = by_id[question_id]
        gold_sessions = [str(sid) for sid in record["answer_session_ids"]]
        gold_answer = record["answer"]
        golds = gold_answer if isinstance(gold_answer, list) else [gold_answer]
        output.append(
            {
                "question_id": question_id,
                "question_type": record["question_type"],
                "arm": ORACLE_ARM,
                "question": record["question"],
                "gold_answer": [str(item) for item in golds],
                "evidence": oracle_session_evidence(
                    record,
                    gold_sessions,
                    max_chars=max_chars,
                    total_content_chars=total_content_chars,
                ),
                "ranked_sessions": gold_sessions,
                "oracle": True,
                "deployable": False,
                "oracle_label_source": "answer_session_ids",
                "content_budget_chars": total_content_chars,
            }
        )
    return output


def main() -> int:
    """读取数据集与样本 ID，写出不可部署的 oracle 冻结证据."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", required=True)
    parser.add_argument("--sample-evidence", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--max-chars", type=int, default=DEFAULT_MAX_CHARS)
    parser.add_argument("--total-content-chars", type=int, default=DEFAULT_TOTAL_CONTENT_CHARS)
    args = parser.parse_args()
    setup_logging(level="INFO", fmt="text")
    rows = build_rows(
        load_dataset(args.dataset),
        load_evidence(args.sample_evidence),
        max_chars=args.max_chars,
        total_content_chars=args.total_content_chars,
    )
    write_jsonl(rows, args.output)
    _logger.info(
        "oracle evidence written; NOT_DEPLOYABLE",
        rows=len(rows),
        output=str(Path(args.output)),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
