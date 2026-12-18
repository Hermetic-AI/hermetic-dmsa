"""多数据集端到端问答评测命令行入口（本地 Ollama）.

用法::

    python -m benchmarks.vertical.multi_cli --kind locomo \
        --dataset F:/ds/hf/justis-xu__memory-eval-zh/locomo/locomo10.json \
        --limit 100 --sample stratified --sample-strategy proportional \
        --qa-judge --output benchmarks/results/vertical-locomo-qa-100.json

结果落盘 JSON 与 Markdown；``official_score`` 恒为 ``None``。
每题成功后写同名 ``.checkpoint.jsonl``，长任务可加 ``--resume`` 续跑。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import subprocess
from pathlib import Path
from typing import Any

from benchmarks.vertical.beam import load_beam
from benchmarks.vertical.external_backends import DEFAULT_TIMEOUT, DEFAULT_URLS, EXTERNAL_ARMS
from benchmarks.vertical.external_run import ExternalRunner
from benchmarks.vertical.gate import DEFAULT_MIN_COVERAGE
from benchmarks.vertical.locomo import load_locomo
from benchmarks.vertical.longmemeval import load_dataset
from benchmarks.vertical.mab import DEFAULT_BLOCK_CHARS, load_mab
from benchmarks.vertical.mem_gallery import load_mem_gallery
from benchmarks.vertical.multi_report import markdown
from benchmarks.vertical.multi_runner import build_metrics, run_records
from benchmarks.vertical.personamem import load_personamem
from benchmarks.vertical.qa import DEFAULT_MODEL, DEFAULT_OLLAMA_URL, QA_ARMS
from benchmarks.vertical.sampling import STRATEGIES, stratified_sample
from benchmarks.vertical.travel import load_travel
from dmsa.observability import get_logger, setup_logging

_logger = get_logger("benchmarks.vertical.multi_cli")
KINDS = ("longmemeval", "locomo", "personamem", "mab", "beam", "mem_gallery", "travel")
#: 可选臂：DMSA 自研臂 + 外部记忆后端臂（mem0 / memobase）。
ARM_CHOICES = (*QA_ARMS, *EXTERNAL_ARMS)


def _dataset_digest(path: Path) -> str | None:
    """计算数据文件 SHA-256；目录返回 None（改为统计文件数与字节数）."""
    if path.is_file():
        return hashlib.sha256(path.read_bytes()).hexdigest()
    return None


def _directory_stats(path: Path) -> tuple[int, int]:
    """统计目录内文件数与总字节数；普通文件返回 (0, 0)."""
    if not path.is_dir():
        return 0, 0
    files = [item for item in path.rglob("*") if item.is_file()]
    return len(files), sum(item.stat().st_size for item in files)


def _git_commit() -> str:
    """尽力读取当前 commit；失败返回 unknown."""
    try:
        return subprocess.run(
            ["git", "rev-parse", "HEAD"], check=True, capture_output=True, text=True
        ).stdout.strip()
    except Exception:
        return "unknown"


def load_records(args: argparse.Namespace) -> list[dict[str, Any]]:
    """按 ``--kind`` 分派到对应适配层."""
    if args.kind == "longmemeval":
        return load_dataset(args.dataset)
    if args.kind == "locomo":
        locomo_categories = (
            tuple(int(item) for item in args.categories) if args.categories else None
        )
        return load_locomo(args.dataset, categories=locomo_categories)
    if args.kind == "personamem":
        if not args.contexts:
            raise SystemExit("--contexts is required for --kind personamem")
        return load_personamem(
            args.dataset, args.contexts, session_size=args.session_size
        )
    if args.kind == "travel":
        return load_travel(args.dataset)
    if args.kind == "beam":
        beam_categories = (
            tuple(str(item) for item in args.beam_categories)
            if args.beam_categories
            else None
        )
        return load_beam(
            args.dataset, categories=beam_categories, max_messages=args.max_messages
        )
    if args.kind == "mem_gallery":
        return load_mem_gallery(
            args.dataset,
            include_image_qa=args.include_image_qa,
            max_files=args.max_files,
        )
    return load_mab(
        args.dataset,
        block_chars=args.block_chars,
        max_context_chars=args.max_context_chars,
        subset=args.subset,
    )


def select_records(
    records: list[dict[str, Any]], args: argparse.Namespace
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """按顺序窗口或分层抽样选择题目；返回 (记录, 抽样审计信息)."""
    if args.sample == "stratified":
        limit = args.limit if args.limit > 0 else len(records)
        selected, metadata = stratified_sample(
            records,
            limit,
            seed=args.seed,
            strategy=args.sample_strategy,
        )
        return selected, metadata
    stop = args.offset + args.limit if args.limit else None
    selected = records[args.offset : stop]
    metadata = {
        "mode": "sequential",
        "offset": args.offset,
        "limit": args.limit,
        "population": len(records),
        "selected": len(selected),
    }
    return selected, metadata


def build_parser() -> argparse.ArgumentParser:
    """构造命令行参数解析器."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kind", choices=KINDS, required=True)
    parser.add_argument("--dataset", required=True)
    parser.add_argument("--contexts", default=None, help="personamem 的共享上下文 jsonl")
    parser.add_argument("--limit", type=int, default=0, help="0 表示全部")
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--sample", choices=("sequential", "stratified"), default="sequential")
    parser.add_argument("--sample-strategy", choices=STRATEGIES, default="proportional")
    parser.add_argument("--seed", type=int, default=20261207)
    parser.add_argument("--resume", action="store_true", help="复用同名检查点中已完成题目")
    parser.add_argument("--arms", nargs="+", choices=ARM_CHOICES, default=list(QA_ARMS))
    parser.add_argument("--external-timeout", type=float, default=DEFAULT_TIMEOUT)
    parser.add_argument("--mem0-url", default=DEFAULT_URLS["mem0"])
    parser.add_argument("--memobase-url", default=DEFAULT_URLS["memobase"])
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--max-chars", type=int, default=1200)
    parser.add_argument("--ollama-url", default=DEFAULT_OLLAMA_URL)
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--gate-min-coverage", type=float, default=DEFAULT_MIN_COVERAGE)
    parser.add_argument("--qa-judge", action="store_true", help="非选择题启用本地 judge")
    parser.add_argument("--cjk", action="store_true", help="CJK 友好的判分与覆盖度")
    parser.add_argument("--categories", nargs="*", default=None, help="locomo category 过滤")
    parser.add_argument("--beam-categories", nargs="*", default=None, help="beam 类别过滤")
    parser.add_argument("--max-messages", type=int, default=0, help="beam 每段最大消息数")
    parser.add_argument("--include-image-qa", action="store_true", help="mem_gallery 保留图题")
    parser.add_argument("--max-files", type=int, default=0, help="mem_gallery 最多对话文件数")
    parser.add_argument("--session-size", type=int, default=10, help="personamem 伪会话大小")
    parser.add_argument("--block-chars", type=int, default=DEFAULT_BLOCK_CHARS)
    parser.add_argument("--max-context-chars", type=int, default=0)
    parser.add_argument("--subset", default="", help="mab 子集名")
    parser.add_argument("--dump-evidence", default=None)
    parser.add_argument("--no-chronological", action="store_true")
    parser.add_argument("--progress-every", type=int, default=5)
    parser.add_argument("--output", required=True)
    return parser


def main() -> int:
    """解析参数、逐题评测并落盘."""
    args = build_parser().parse_args()
    setup_logging(level="INFO", fmt="text")
    dataset_path = Path(args.dataset)
    records = load_records(args)
    selected, sampling = select_records(records, args)
    if not selected:
        raise SystemExit("no records selected")
    arms = tuple(args.arms)
    output = Path(args.output)
    dump_path = Path(args.dump_evidence) if args.dump_evidence else None
    if dump_path and not args.resume:
        dump_path.parent.mkdir(parents=True, exist_ok=True)
        dump_path.write_text("", encoding="utf-8")
    _logger.info(
        "multi qa start", kind=args.kind, records=len(selected), arms=list(arms),
        top_k=args.top_k, model=args.model, judge=args.qa_judge, cjk=args.cjk,
        sampling=sampling, resume=args.resume,
    )
    runner = ExternalRunner.create(
        arms,
        urls={"mem0": args.mem0_url, "memobase": args.memobase_url},
        timeout=args.external_timeout,
    )
    try:
        rows, errors, wall = run_records(
            selected,
            arms=arms,
            output=output,
            top_k=args.top_k,
            max_chars=args.max_chars,
            ollama_url=args.ollama_url,
            model=args.model,
            chronological=not args.no_chronological,
            gate_min_coverage=args.gate_min_coverage,
            use_judge=args.qa_judge,
            use_cjk=args.cjk,
            dump_path=dump_path,
            resume=args.resume,
            progress_every=args.progress_every,
            external=runner,
        )
    finally:
        runner.close()
    file_count, total_bytes = _directory_stats(dataset_path)
    report = {
        "evaluation_type": args.kind,
        "run_metadata": {
            "kind": args.kind,
            "external_backends": runner.describe(),
            "dataset": str(dataset_path),
            "contexts": args.contexts,
            "dataset_sha256": _dataset_digest(dataset_path),
            "dataset_file_count": file_count,
            "dataset_bytes": total_bytes,
            "record_count": len(rows),
            "error_count": len(errors),
            "sampling": sampling,
            "offset": args.offset,
            "limit": args.limit,
            "arms": list(arms),
            "top_k": args.top_k,
            "max_chars": args.max_chars,
            "model": args.model,
            "ollama_url": args.ollama_url,
            "gate_min_coverage": args.gate_min_coverage,
            "judge_enabled": args.qa_judge,
            "judge_verified": False,
            "cjk_scoring": args.cjk,
            "categories": args.categories,
            "beam_categories": args.beam_categories,
            "max_messages": args.max_messages,
            "include_image_qa": args.include_image_qa,
            "max_files": args.max_files,
            "session_size": args.session_size,
            "block_chars": args.block_chars,
            "max_context_chars": args.max_context_chars,
            "evidence_dump": str(dump_path) if dump_path else None,
            "resume": args.resume,
            "git_commit": _git_commit(),
            "python": platform.python_version(),
            "wall_seconds": wall,
            "notes": [
                "端到端：模型只依据 DMSA 检索到的证据作答。",
                "确定性判分为 substring / token-F1；judge 为本地模型且未标定。",
                "无会话级 gold 的数据集 evidence_recall 为 null，不计为 0。",
                "official_score 为 null：本结果不是任何官方或竞赛成绩。",
            ],
        },
        "official_score": None,
        "metrics": build_metrics(rows, arms),
        "errors": errors,
        "rows": rows,
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    output.with_suffix(".md").write_text(markdown(report), encoding="utf-8")
    _logger.info(
        "multi qa wrote results", json=str(output), records=len(rows), errors=len(errors)
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
