"""把检索层 ``--dump-hits`` 转成问答重放可用的冻结证据 JSONL.

用途：hybrid 全量检索已经做过写入与嵌入，若再跑 ``qa_cli`` 会重复付出
约 1 小时的 embedding 成本。转储里保存了每条命中的分数与正文，本模块按
与 ``qa.hits_evidence`` 完全相同的格式拼接，并从原始数据集补回 gold answer，
这样 ``replay_compare`` 可以直接在同一份证据上重放回答模型。

注意：只转换 ``hits`` 存在的行；检索臂名 ``hybrid``/``sparse`` 映射为问答臂
``hybrid_evidence``/``sparse_evidence``。``official_score`` 恒为 ``None``。
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from benchmarks.vertical.longmemeval import load_dataset
from dmsa.observability import get_logger, setup_logging

_logger = get_logger("benchmarks.vertical.hits_evidence")
ARM_MAP = {"hybrid": "hybrid_evidence", "sparse": "sparse_evidence"}
REQUIRED_DUMP_FIELDS = ("question_id", "question_type", "arm", "hits")


def evidence_text(hits: list[dict[str, Any]], max_chars: int) -> str:
    """按 ``hits_evidence`` 的编号与字符预算拼接命中正文."""
    blocks: list[str] = []
    for index, hit in enumerate(hits, start=1):
        text = str(hit.get("content") or "").strip()
        blocks.append(f"[evidence {index}]\n{text[:max_chars]}")
    return "\n\n".join(blocks)


def load_dump(path: str | Path) -> list[dict[str, Any]]:
    """读取 JSONL 并校验必需字段."""
    rows: list[dict[str, Any]] = []
    for number, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        item = json.loads(line)
        missing = [field for field in REQUIRED_DUMP_FIELDS if field not in item]
        if missing:
            raise ValueError(f"line {number} missing fields: {missing}")
        rows.append(item)
    return rows


def convert_rows(
    rows: list[dict[str, Any]],
    records: list[dict[str, Any]],
    *,
    dump_arm: str = "hybrid",
    max_chars: int = 1200,
    embedding_fingerprint: str | None = None,
) -> list[dict[str, Any]]:
    """把指定检索臂的命中转成证据行；找不到 gold answer 时抛错.

    ``embedding_fingerprint`` 来自检索落盘的 ``run_metadata.embedder.fingerprint``
    （方案 §2.5: 合表校验需要嵌入指纹）, 盖到每行证据上供合表时与检索文件比对.
    """
    answers = {str(record["question_id"]): record["answer"] for record in records}
    questions = {str(record["question_id"]): record["question"] for record in records}
    output: list[dict[str, Any]] = []
    for row in rows:
        if row["arm"] != dump_arm:
            continue
        question_id = str(row["question_id"])
        if question_id not in answers:
            raise ValueError(f"question_id not found in dataset: {question_id}")
        raw_gold = answers[question_id]
        golds = [str(item) for item in (raw_gold if isinstance(raw_gold, list) else [raw_gold])]
        hits = row.get("hits")
        if not isinstance(hits, list):
            raise ValueError(f"hits must be a list: {question_id}")
        line = {
            "question_id": question_id,
            "question_type": row["question_type"],
            "arm": ARM_MAP.get(dump_arm, f"{dump_arm}_evidence"),
            "question": questions.get(question_id, row.get("question", "")),
            "gold_answer": golds,
            "evidence": evidence_text(hits, max_chars),
            "ranked_sessions": row.get("ranked") or [],
        }
        if embedding_fingerprint:
            line["embedding_fingerprint"] = embedding_fingerprint
        output.append(line)
    return output


def write_jsonl(rows: list[dict[str, Any]], path: str | Path) -> None:
    """写出冻结证据 JSONL."""
    output = Path(path)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows),
        encoding="utf-8",
    )


def main() -> int:
    """命令行入口."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dump", required=True)
    parser.add_argument("--dataset", required=True)
    parser.add_argument("--dump-arm", choices=sorted(ARM_MAP), default="hybrid")
    parser.add_argument("--max-chars", type=int, default=1200)
    parser.add_argument(
        "--embedding-fingerprint",
        default=None,
        help="检索报告 run_metadata.embedder.fingerprint, 供合表校验比对嵌入模型",
    )
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    setup_logging(level="INFO", fmt="text")
    if args.max_chars <= 0:
        parser.error("--max-chars must be positive")
    rows = convert_rows(
        load_dump(args.dump),
        load_dataset(args.dataset),
        dump_arm=args.dump_arm,
        max_chars=args.max_chars,
        embedding_fingerprint=args.embedding_fingerprint,
    )
    if not rows:
        parser.error("no rows selected; check --dump-arm and dump completeness")
    write_jsonl(rows, args.output)
    _logger.info("frozen evidence written", rows=len(rows), output=str(args.output))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
