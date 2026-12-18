"""多数据集评测循环与增量落盘.

``multi_cli`` 只负责参数和数据加载；本模块负责逐题执行、失败隔离、
JSONL 检查点与最终报告组装。检查点用于数小时的本地模型运行：
每题成功后立即追加一行，中断后可用同一 ``--resume`` 跳过已完成题目。
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from benchmarks.vertical.external_run import ExternalRunner
from benchmarks.vertical.multi_report import aggregate
from benchmarks.vertical.multi_run import evaluate_record
from dmsa.observability import get_logger

_logger = get_logger("benchmarks.vertical.multi_runner")


def checkpoint_path(output: Path) -> Path:
    """返回与结果 JSON 同名的 JSONL 检查点路径."""
    return output.with_suffix(".checkpoint.jsonl")


def load_checkpoint(path: Path) -> dict[str, dict[str, Any]]:
    """读取检查点，按 question_id 索引；损坏的末行忽略."""
    if not path.exists():
        return {}
    rows: dict[str, dict[str, Any]] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        question_id = row.get("question_id")
        if isinstance(question_id, str):
            rows[question_id] = row
    return rows


def _append_checkpoint(path: Path, row: dict[str, Any]) -> None:
    """追加一条成功记录并立即刷新，降低中断丢结果风险."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(row, ensure_ascii=False) + "\n")
        handle.flush()


def run_records(
    records: list[dict[str, Any]],
    *,
    arms: tuple[str, ...],
    output: Path,
    top_k: int,
    max_chars: int,
    ollama_url: str,
    model: str,
    chronological: bool,
    gate_min_coverage: float,
    use_judge: bool,
    use_cjk: bool,
    dump_path: Path | None,
    resume: bool,
    progress_every: int,
    external: ExternalRunner | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, str]], float]:
    """执行所选记录，返回 (rows, errors, wall_seconds)."""
    path = checkpoint_path(output)
    completed = load_checkpoint(path) if resume else {}
    if not resume and path.exists():
        path.unlink()
    rows: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    started = time.time()
    for index, record in enumerate(records, start=1):
        question_id = str(record.get("question_id"))
        previous = completed.get(question_id)
        if previous is not None and all(
            arm in previous.get("arms", {}) for arm in arms
        ):
            rows.append(previous)
            continue
        try:
            row = evaluate_record(
                record,
                arms=arms,
                top_k=top_k,
                max_chars=max_chars,
                ollama_url=ollama_url,
                model=model,
                chronological=chronological,
                gate_min_coverage=gate_min_coverage,
                use_judge=use_judge,
                use_cjk=use_cjk,
                keep_evidence=dump_path is not None,
                external=external,
            )
        except Exception as exc:  # 单题失败不终止整轮
            errors.append(
                {
                    "question_id": question_id,
                    "error": f"{type(exc).__name__}: {exc}",
                }
            )
            _logger.warning("record failed", question_id=question_id, error=str(exc)[:160])
            continue
        if dump_path:
            _dump_evidence(dump_path, row)
        _append_checkpoint(path, row)
        rows.append(row)
        if progress_every and index % progress_every == 0:
            _logger.info(
                "multi qa progress",
                done=index,
                total=len(records),
                ok=len(rows),
                errors=len(errors),
                seconds=round(time.time() - started, 1),
            )
    return rows, errors, round(time.time() - started, 1)


def _dump_evidence(path: Path, row: dict[str, Any]) -> None:
    """把每臂证据文本追加到 JSONL，供人工审计."""
    with path.open("a", encoding="utf-8") as handle:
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


def build_metrics(rows: list[dict[str, Any]], arms: tuple[str, ...]) -> dict[str, Any]:
    """组装整体与分层指标（独立函数便于测试）."""
    return aggregate(rows, arms)
