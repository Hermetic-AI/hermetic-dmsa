"""垂直领域检索层评测命令行入口（LongMemEval）.

用法::

    .venv/Scripts/python.exe -m benchmarks.vertical.cli --limit 20
    .venv/Scripts/python.exe -m benchmarks.vertical.cli \
        --output benchmarks/results/vertical-longmemeval-sparse.json

结果同时落盘 JSON 与 Markdown；``official_score`` 恒为 ``None``。
hybrid 是默认检索配置：配置 ``--embedder tei|ollama`` 时默认臂含 hybrid
（LongMemEval-S 500 题配对证据见 ``docs/evaluation-runbook.md``）。
"""

from __future__ import annotations

import argparse
import dataclasses
import hashlib
import json
import platform
import subprocess
import time
from pathlib import Path
from typing import Any

import dmsa
from benchmarks.vertical.embedders import make_embedder
from benchmarks.vertical.longmemeval import ARMS, aggregate, evaluate_record, load_dataset
from dmsa.memory import SearchPolicy
from dmsa.observability import get_logger, setup_logging

_logger = get_logger("benchmarks.vertical.cli")
DEFAULT_DATASET = (
    "data/vertical-eval/hf/xiaowu0162__longmemeval-cleaned/longmemeval_s_cleaned.json"
)
# hybrid 是默认检索配置（LongMemEval-S 500 题配对证据，见 docs/evaluation-runbook.md）；
# 未配置 embedder 时 dense 通道不可用，回退到纯稀疏臂。
DEFAULT_ARMS: tuple[str, ...] = ("sparse", "sparse_as_of", "recency")
DEFAULT_ARMS_WITH_EMBEDDER: tuple[str, ...] = (
    "hybrid",
    "sparse",
    "sparse_as_of",
    "recency",
)


def default_arms(embedder_kind: str | None) -> tuple[str, ...]:
    """返回检索层默认臂：配置 embedder 时 hybrid 排在首位."""
    if not embedder_kind or embedder_kind == "none":
        return DEFAULT_ARMS
    if embedder_kind in ("tei", "ollama"):
        return DEFAULT_ARMS_WITH_EMBEDDER
    raise ValueError(f"unknown embedder kind: {embedder_kind}")


def _git_commit() -> str:
    """尽力读取当前 commit；失败返回 unknown."""
    try:
        return subprocess.run(
            ["git", "rev-parse", "HEAD"],
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()
    except Exception:
        return "unknown"


def _parse_top_ks(value: str) -> tuple[int, ...]:
    """解析 top-k 列表."""
    try:
        parsed = tuple(sorted({int(item) for item in value.split(",") if item.strip()}))
    except ValueError as exc:
        raise argparse.ArgumentTypeError("top-ks must be integers") from exc
    if not parsed or parsed[0] <= 0:
        raise argparse.ArgumentTypeError("top-ks must be positive")
    return parsed


def _markdown(report: dict[str, Any]) -> str:
    """生成可审计的简短结果摘要."""
    top_ks = report["run_metadata"]["top_ks"]
    lines = [
        "# Vertical memory evaluation — LongMemEval retrieval layer",
        "",
        "> 检索层代理指标：无模型、无回答生成，`official_score` 为 null，不是任何官方成绩。",
        "",
        f"Dataset SHA-256: `{report['run_metadata']['dataset_sha256']}`",
        f"Commit: `{report['run_metadata']['git_commit']}` · "
        f"Records: {report['run_metadata']['record_count']}",
        "",
        "## Overall",
        "",
        "| Arm | Tasks | "
        + " | ".join(f"R_any@{k}" for k in top_ks)
        + " | MRR | mean search ms |",
        "|---|---:|" + "---:|" * (len(top_ks) + 2),
    ]
    for arm, values in report["metrics"]["overall"].items():
        cells = [f"{values.get(f'recall_any@{k}', 0):.3f}" for k in top_ks]
        lines.append(
            f"| {arm} | {values['task_count']} | " + " | ".join(cells)
            + f" | {values.get('mrr', 0):.3f} | {values.get('mean_search_ms', 0):.2f} |"
        )
    type_k = max(top_ks)
    lines.extend(
        [
            "",
            "## By question type",
            "",
            f"| Type | Arm | Tasks | R_any@{type_k} | MRR |",
            "|---|---|---:|---:|---:|",
        ]
    )
    for question_type, arms in report["metrics"]["by_question_type"].items():
        for arm, values in arms.items():
            lines.append(
                f"| {question_type} | {arm} | {values['task_count']} | "
                f"{values.get(f'recall_any@{type_k}', 0):.3f} | {values.get('mrr', 0):.3f} |"
            )
    return "\n".join(lines) + "\n"


def main() -> int:
    """解析参数、逐题评测并落盘结果."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", default=DEFAULT_DATASET)
    parser.add_argument("--limit", type=int, default=0, help="0 表示全部")
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--top-ks", type=_parse_top_ks, default=(1, 5, 10, 20))
    parser.add_argument(
        "--arms",
        nargs="+",
        choices=ARMS,
        default=None,
        help="默认：配置 --embedder 时含 hybrid（默认检索配置），否则纯稀疏臂",
    )
    parser.add_argument(
        "--embedder", choices=("none", "tei", "ollama"), default="none"
    )
    parser.add_argument(
        "--dump-hits", default=None, help="把每题每臂的命中（分数+正文）导出为 JSONL"
    )
    parser.add_argument("--hit-chars", type=int, default=4000)
    parser.add_argument("--embedding-base-url", default=None)
    parser.add_argument("--embedding-model", default=None)
    parser.add_argument("--embedding-dim", type=int, default=None)
    parser.add_argument(
        "--output", default="benchmarks/results/vertical-longmemeval-sparse.json"
    )
    parser.add_argument("--progress-every", type=int, default=25)
    parser.add_argument("--no-chronological", action="store_true")
    args = parser.parse_args()
    setup_logging(level="INFO", fmt="text")

    dataset_path = Path(args.dataset)
    records = load_dataset(dataset_path)
    stop = args.offset + args.limit if args.limit else None
    selected = records[args.offset : stop]
    if not selected:
        parser.error("no records selected")
    arms = tuple(args.arms) if args.arms else default_arms(args.embedder)
    top_ks = tuple(args.top_ks)
    embedder = make_embedder(
        args.embedder,
        base_url=args.embedding_base_url,
        model=args.embedding_model,
        dimension=args.embedding_dim,
    )
    if "hybrid" in arms and embedder is None:
        parser.error("hybrid arm requires --embedder tei or --embedder ollama")
    _logger.info(
        "vertical eval start",
        records=len(selected),
        arms=list(arms),
        top_ks=list(top_ks),
        embedder=getattr(embedder, "fingerprint", None),
    )

    rows: list[dict[str, Any]] = []
    dump_path = Path(args.dump_hits) if args.dump_hits else None
    if dump_path:
        dump_path.parent.mkdir(parents=True, exist_ok=True)
        dump_path.write_text("", encoding="utf-8")
    started = time.time()
    for index, record in enumerate(selected, start=1):
        row = evaluate_record(
            record,
            top_ks=top_ks,
            arms=arms,
            chronological=not args.no_chronological,
            embedder=embedder,
            keep_hits=dump_path is not None,
            hit_chars=args.hit_chars,
        )
        if dump_path:
            with dump_path.open("a", encoding="utf-8") as handle:
                for arm, values in row["arms"].items():
                    handle.write(
                        json.dumps(
                            {
                                "question_id": row["question_id"],
                                "question_type": row["question_type"],
                                "question": record["question"],
                                "arm": arm,
                                "gold_session_ids": [
                                    str(item) for item in record["answer_session_ids"]
                                ],
                                "ranked": values["ranked"],
                                "hits": values.pop("hits", []),
                            },
                            ensure_ascii=False,
                        )
                        + "\n"
                    )
        rows.append(row)
        if args.progress_every and index % args.progress_every == 0:
            _logger.info(
                "vertical eval progress",
                done=index,
                total=len(selected),
                seconds=round(time.time() - started, 1),
            )

    report = {
        "run_metadata": {
            "dataset": str(dataset_path),
            "dataset_sha256": hashlib.sha256(dataset_path.read_bytes()).hexdigest(),
            "dataset_license": "MIT (HF xiaowu0162/longmemeval-cleaned)",
            "record_count": len(rows),
            "offset": args.offset,
            "limit": args.limit,
            "top_ks": list(top_ks),
            "arms": list(arms),
            "chronological_ingest": not args.no_chronological,
            "hits_dump": str(dump_path) if dump_path else None,
            "search_policy": dataclasses.asdict(SearchPolicy()),
            "embedder": (
                {
                    "kind": args.embedder,
                    "fingerprint": embedder.fingerprint,
                    "base_url": embedder.base_url,
                    "model": embedder.model,
                    "dimension": embedder.dimension,
                }
                if embedder is not None
                else None
            ),
            "git_commit": _git_commit(),
            "python": platform.python_version(),
            "dmsa_version": getattr(dmsa, "__version__", "unknown"),
            "wall_seconds": round(time.time() - started, 1),
            "notes": [
                "检索层代理指标：只判断证据会话是否进入 top-k，不生成回答。",
                (
                    "sparse/sparse_as_of 臂在同库上用 dense_weight=0 做配对消融。"
                    if embedder is not None
                    else "本次无 embedding：sparse 臂只有词面与精确通道。"
                ),
                "official_score 为 null：本结果不是任何官方或竞赛成绩。",
            ],
        },
        "official_score": None,
        "metrics": aggregate(rows, top_ks, arms),
        "rows": rows,
    }
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    output.with_suffix(".md").write_text(_markdown(report), encoding="utf-8")
    _logger.info(
        "vertical eval wrote results", json=str(output), markdown=str(output.with_suffix(".md"))
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
