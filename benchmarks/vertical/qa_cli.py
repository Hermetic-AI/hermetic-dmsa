"""LongMemEval 端到端问答评测命令行入口（本地 Ollama）.

用法::

    .venv/Scripts/python.exe -m benchmarks.vertical.qa_cli --limit 20
    .venv/Scripts/python.exe -m benchmarks.vertical.qa_cli \
        --arms sparse_evidence sparse_evidence_dated sparse_evidence_gated \
        --preference-embedder tei --output benchmarks/results/vertical-longmemeval-qa-v2.json

结果落盘 JSON 与 Markdown；``official_score`` 恒为 ``None``。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import subprocess
import time
from pathlib import Path
from typing import Any

from benchmarks.vertical.embedders import make_embedder
from benchmarks.vertical.gate import DEFAULT_MIN_COVERAGE, DEFAULT_MIN_HITS
from benchmarks.vertical.longmemeval import load_dataset
from benchmarks.vertical.ollama_provenance import (
    inspect_model,
    resolve_system_delivery,
    system_delivery_flags,
)
from benchmarks.vertical.qa import (
    DEFAULT_MODEL,
    DEFAULT_OLLAMA_URL,
    QA_ARMS,
    evaluate_record,
    parse_arm,
)
from benchmarks.vertical.qa_markdown import render_markdown
from benchmarks.vertical.qa_metrics import aggregate
from benchmarks.vertical.scoring import RULE_ROUTING_VERSION
from dmsa.observability import get_logger, setup_logging

_logger = get_logger("benchmarks.vertical.qa_cli")
DEFAULT_DATASET = (
    "data/vertical-eval/hf/xiaowu0162__longmemeval-cleaned/longmemeval_s_cleaned.json"
)


def _git_commit() -> str:
    """尽力读取当前 commit；失败返回 unknown."""
    try:
        return subprocess.run(
            ["git", "rev-parse", "HEAD"], check=True, capture_output=True, text=True
        ).stdout.strip()
    except Exception:
        return "unknown"


def _markdown(report: dict[str, Any]) -> str:
    """兼容旧导入：Markdown 渲染实现已移到 ``qa_markdown``."""
    return render_markdown(report)


def main() -> int:
    """解析参数、逐题端到端评测并落盘."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", default=DEFAULT_DATASET)
    parser.add_argument("--limit", type=int, default=0, help="0 表示全部")
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument(
        "--arms",
        nargs="+",
        default=list(QA_ARMS),
        help="臂名；门臂可带阈值后缀，如 sparse_evidence_gated@0.7",
    )
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--max-chars", type=int, default=1200)
    parser.add_argument("--ollama-url", default=DEFAULT_OLLAMA_URL)
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--gate-min-coverage", type=float, default=DEFAULT_MIN_COVERAGE)
    parser.add_argument("--gate-min-hits", type=int, default=DEFAULT_MIN_HITS)
    parser.add_argument(
        "--preference-embedder", choices=("none", "tei", "ollama"), default="none"
    )
    parser.add_argument(
        "--retrieval-embedder",
        choices=("none", "tei", "ollama"),
        default="none",
        help="hybrid_evidence 的稠密通道；与偏好判分嵌入器相互独立",
    )
    parser.add_argument("--embedding-base-url", default=None)
    parser.add_argument("--embedding-model", default=None)
    parser.add_argument("--embedding-dim", type=int, default=None)
    parser.add_argument("--judge", action="store_true", help="额外跑未标定的 LLM judge")
    parser.add_argument("--dump-evidence", default=None, help="把每题证据导出为 JSONL")
    parser.add_argument(
        "--output", default="benchmarks/results/vertical-longmemeval-qa.json"
    )
    parser.add_argument("--progress-every", type=int, default=10)
    parser.add_argument("--no-chronological", action="store_true")
    parser.add_argument(
        "--system-delivery",
        choices=("auto", "chat_role", "embedded", "embedded_user_only"),
        default="auto",
        help="embedded 同时保留 system role；embedded_user_only 省略 system role",
    )
    args = parser.parse_args()
    setup_logging(level="INFO", fmt="text")

    dataset_path = Path(args.dataset)
    records = load_dataset(dataset_path)
    stop = args.offset + args.limit if args.limit else None
    selected = records[args.offset : stop]
    if not selected:
        parser.error("no records selected")
    arms = tuple(args.arms)
    unknown_arms = [arm for arm in arms if parse_arm(arm)[0] not in QA_ARMS]
    if unknown_arms:
        parser.error(f"unknown arms: {unknown_arms}")
    provenance = inspect_model(args.ollama_url, args.model)
    delivery = resolve_system_delivery(
        args.system_delivery, bool(provenance["system_role_rendered"])
    )
    embed_system, send_system_role = system_delivery_flags(delivery)
    embedder = make_embedder(args.preference_embedder)
    retrieval_embedder = make_embedder(
        args.retrieval_embedder,
        base_url=args.embedding_base_url,
        model=args.embedding_model,
        dimension=args.embedding_dim,
    )
    if any(parse_arm(arm)[0].startswith("hybrid_evidence") for arm in arms) and (
        retrieval_embedder is None
    ):
        parser.error("hybrid_evidence requires --retrieval-embedder tei|ollama")
    dump_path = Path(args.dump_evidence) if args.dump_evidence else None
    if dump_path:
        dump_path.parent.mkdir(parents=True, exist_ok=True)
        dump_path.write_text("", encoding="utf-8")
    _logger.info(
        "vertical qa start",
        records=len(selected),
        arms=list(arms),
        top_k=args.top_k,
        model=args.model,
        gate=args.gate_min_coverage,
        preference_embedder=args.preference_embedder,
        judge=args.judge,
    )

    rows: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    started = time.time()
    for index, record in enumerate(selected, start=1):
        try:
            row = evaluate_record(
                record,
                arms=arms,
                top_k=args.top_k,
                max_chars=args.max_chars,
                ollama_url=args.ollama_url,
                model=args.model,
                chronological=not args.no_chronological,
                gate_min_coverage=args.gate_min_coverage,
                gate_min_hits=args.gate_min_hits,
                preference_embedder=embedder,
                retrieval_embedder=retrieval_embedder,
                use_judge=args.judge,
                keep_evidence=dump_path is not None,
                embed_system_in_prompt=embed_system,
                send_system_role=send_system_role,
            )
        except Exception as exc:  # 单题失败不终止整轮
            errors.append(
                {
                    "question_id": str(record.get("question_id")),
                    "error": f"{type(exc).__name__}: {exc}",
                }
            )
            _logger.warning(
                "record failed",
                question_id=record.get("question_id"),
                error=str(exc)[:160],
            )
            continue
        if dump_path:
            with dump_path.open("a", encoding="utf-8") as handle:
                for arm, values in row["arms"].items():
                    handle.write(
                        json.dumps(
                            {
                                "question_id": row["question_id"],
                                "question_type": row["question_type"],
                                "arm": arm,
                                "question": row["question"],
                                "gold_answer": row["gold_answer"],
                                "evidence": values.pop("evidence_text", ""),
                            },
                            ensure_ascii=False,
                        )
                        + "\n"
                    )
        rows.append(row)
        if args.progress_every and index % args.progress_every == 0:
            _logger.info(
                "vertical qa progress",
                done=index,
                total=len(selected),
                ok=len(rows),
                errors=len(errors),
                seconds=round(time.time() - started, 1),
            )

    report = {
        "run_metadata": {
            "dataset": str(dataset_path),
            "dataset_sha256": hashlib.sha256(dataset_path.read_bytes()).hexdigest(),
            "dataset_license": "MIT (HF xiaowu0162/longmemeval-cleaned)",
            "record_count": len(rows),
            "error_count": len(errors),
            "offset": args.offset,
            "limit": args.limit,
            "arms": list(arms),
            "top_k": args.top_k,
            "max_chars": args.max_chars,
            "model": args.model,
            "ollama_url": args.ollama_url,
            "system_delivery": delivery,
            "system_delivery_requested": args.system_delivery,
            "ollama_template": provenance,
            "gate_min_coverage": args.gate_min_coverage,
            "gate_min_hits": args.gate_min_hits,
            "preference_embedder": args.preference_embedder,
            "retrieval_embedder": (
                {
                    "kind": args.retrieval_embedder,
                    "fingerprint": retrieval_embedder.fingerprint,
                    "model": retrieval_embedder.model,
                    "dimension": retrieval_embedder.dimension,
                }
                if retrieval_embedder is not None
                else None
            ),
            "judge_enabled": args.judge,
            "judge_verified": False,
            "rule_routing_version": RULE_ROUTING_VERSION if args.judge else None,
            "evidence_dump": str(dump_path) if dump_path else None,
            "git_commit": _git_commit(),
            "python": platform.python_version(),
            "wall_seconds": round(time.time() - started, 1),
            "notes": [
                "端到端：模型只依据 DMSA 检索到的证据作答；gated 臂在证据无关时直接答 UNKNOWN。",
                "弃答阈值按先验固定，未在公开测试答案上调参。",
                "偏好题用规则 + embedding 判分；judge 未标定，不进主指标。",
                "official_score 为 null：本结果不是任何官方或竞赛成绩。",
            ],
        },
        "official_score": None,
        "metrics": aggregate(rows, arms),
        "errors": errors,
        "rows": rows,
    }
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    output.with_suffix(".md").write_text(_markdown(report), encoding="utf-8")
    _logger.info(
        "vertical qa wrote results",
        json=str(output),
        markdown=str(output.with_suffix(".md")),
        records=len(rows),
        errors=len(errors),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
