"""在同一份冻结证据上对比多个回答模型，用来分离"记忆 vs 模型"的贡献.

与 ``answer_replay`` 的区别：一次跑多个模型规格，并输出并排对比表。证据完全相同、
判分完全相同，因此准确率差异只能来自回答层。

用法::

    .venv/Scripts/python.exe -m benchmarks.vertical.replay_compare \
        --evidence benchmarks/results/vertical-longmemeval-qa-v2-evidence.jsonl \
        --spec '{"label":"eval-4b","model":"dmsa-eval-qwen3:4b",
                 "base_url":"http://127.0.0.1:11434","protocol":"ollama"}' \
        --spec '{"label":"qwen3-14b","model":"qwen3:14b",
                 "base_url":"http://127.0.0.1:11434","protocol":"ollama"}' \
        --output benchmarks/results/vertical-model-compare.json

边界声明：``official_score`` 恒为 ``None``；检索口径在重放里不可用。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import time
from pathlib import Path
from typing import Any

from benchmarks.vertical.answer_replay import ask_openai, load_evidence, replay_line
from benchmarks.vertical.qa import ask_ollama
from benchmarks.vertical.qa_metrics import aggregate
from benchmarks.vertical.replay_spec import parse_spec, system_prompt
from benchmarks.vertical.scoring import refresh_preference_rules
from dmsa.observability import get_logger, setup_logging

_logger = get_logger("benchmarks.vertical.replay_compare")
METRIC_KEYS = (
    "answered_rate",
    "abstain_rate",
    "answer_accuracy",
    "end_to_end_accuracy",
    "mean_f1",
    "mean_seconds",
)


def run_spec(
    lines: list[dict[str, Any]],
    spec: dict[str, str],
    *,
    extraction: str = "first_line",
    max_tokens: int = 0,
) -> dict[str, Any]:
    """在冻结证据上跑一个模型规格，返回 rows、指标与错误."""
    resolved_tokens = max_tokens or (512 if spec["protocol"] == "openai" else 128)
    num_ctx = int(spec.get("num_ctx", "4096"))
    forced = spec.get("force_answer", "").lower() == "true"
    prompt_mode = spec.get("prompt_mode", "memory")
    system = system_prompt(prompt_mode, forced)
    embed_system = spec.get("embed_system_in_prompt", "false").lower() == "true"
    send_system_role = spec.get("send_system_role", "true").lower() == "true"
    stop_at_newline = spec.get("stop_at_newline", "false").lower() == "true"
    stop = ["\n"] if stop_at_newline else None
    chat_system = system if send_system_role else None
    if not embed_system and chat_system is None:
        raise ValueError("send_system_role=false requires embed_system_in_prompt=true")
    api_key = ""
    if spec["protocol"] == "openai":
        api_key = os.environ.get(spec["api_key_env"], "")
        if not api_key:
            raise ValueError(f"{spec['api_key_env']} is required for openai protocol")

    def chat(prompt: str) -> dict[str, Any]:
        if embed_system:
            prompt = f"Instructions: {system}\n\n{prompt}"
        if spec["protocol"] == "openai":
            return ask_openai(
                spec["base_url"],
                spec["model"],
                prompt,
                api_key=api_key,
                num_predict=resolved_tokens,
                system=chat_system,
                stop=stop,
            )
        return ask_ollama(
            spec["base_url"],
            spec["model"],
            prompt,
            num_predict=resolved_tokens,
            num_ctx=num_ctx,
            system=chat_system,
            stop=stop,
        )

    rows: dict[str, dict[str, Any]] = {}
    errors: list[dict[str, str]] = []
    started = time.time()
    for index, line in enumerate(lines, start=1):
        key = str(line["question_id"])
        row = rows.setdefault(
            key,
            {
                "question_id": key,
                "question_type": line["question_type"],
                "question": line["question"],
                "gold_answer": line["gold_answer"],
                "arms": {},
            },
        )
        try:
            replay_input = {**line, "evidence": ""} if prompt_mode == "prior" else line
            row["arms"][str(line["arm"])] = replay_line(
                replay_input, chat, extraction=extraction, force_answer=forced
            )
        except Exception as exc:  # 单条失败不终止整轮
            errors.append({"question_id": key, "arm": str(line["arm"]), "error": str(exc)[:200]})
        if index % 25 == 0 or index == len(lines):
            _logger.info(
                "replay progress",
                done=index,
                total=len(lines),
                errors=len(errors),
                seconds=round(time.time() - started, 1),
            )
    row_list = list(rows.values())
    arms = tuple(sorted({str(line["arm"]) for line in lines}))
    refresh_preference_rules(row_list)
    return {
        "spec": spec,
        "extraction": extraction,
        "max_tokens": resolved_tokens,
        "num_ctx": num_ctx,
        "force_answer": spec.get("force_answer", "").lower() == "true",
        "prompt_mode": prompt_mode,
        "embed_system_in_prompt": embed_system,
        "send_system_role": send_system_role,
        "system_delivery": (
            "embedded_user_only" if embed_system and not send_system_role
            else "embedded_plus_chat_role" if embed_system
            else "chat_role"
        ),
        "stop_at_newline": stop_at_newline,
        "stop_strings": stop or [],
        "system_prompt_sha256": hashlib.sha256(system.encode("utf-8")).hexdigest(),
        "record_count": len(row_list),
        "error_count": len(errors),
        "wall_seconds": round(time.time() - started, 1),
        "metrics": aggregate(row_list, arms),
        "errors": errors,
        "rows": row_list,
    }


def compare(runs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """把多个模型的指标压成并排对比行（每行 = 模型 × 臂）."""
    table: list[dict[str, Any]] = []
    for run in runs:
        label = run["spec"]["label"]
        for arm, values in run["metrics"]["overall"].items():
            row = {"label": label, "arm": arm, "task_count": values.get("task_count", 0)}
            for key in METRIC_KEYS:
                row[key] = values.get(key)
            table.append(row)
    return table


def markdown(table: list[dict[str, Any]], runs: list[dict[str, Any]]) -> str:
    """渲染对比表."""
    lines = [
        "# Model comparison on frozen evidence",
        "",
        "> 同一份证据、同一套判分，只换回答模型；`official_score` 为 null。",
        "",
        "| Model | Arm | Tasks | answered | abstain | answer acc | e2e acc | mean F1 | mean s |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for row in table:
        cells = [
            "—"
            if row[key] is None
            else (f"{row[key]:.3f}" if isinstance(row[key], float) else str(row[key]))
            for key in METRIC_KEYS
        ]
        lines.append(
            f"| {row['label']} | {row['arm']} | {row['task_count']} | " + " | ".join(cells) + " |"
        )
    lines.extend(["", "## Runs", ""])
    for run in runs:
        spec = run["spec"]
        lines.append(
            f"- `{spec['label']}`: model={spec['model']} protocol={spec['protocol']} "
            f"extraction={run['extraction']} max_tokens={run['max_tokens']} "
            f"records={run['record_count']} errors={run['error_count']} "
            f"wall={run['wall_seconds']}s"
        )
    return "\n".join(lines) + "\n"


def main() -> int:
    """解析参数、逐模型重放并落盘对比结果."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence", required=True)
    parser.add_argument("--spec", action="append", default=[], help="可重复的 JSON 模型规格")
    parser.add_argument("--spec-file", default=None, help="JSON 数组形式的模型规格文件")
    parser.add_argument("--extraction", choices=("first_line", "tail"), default="first_line")
    parser.add_argument("--max-tokens", type=int, default=0)
    parser.add_argument("--arms", nargs="+", default=None)
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--output", default="benchmarks/results/vertical-model-compare.json")
    args = parser.parse_args()
    setup_logging(level="INFO", fmt="text")

    raw_specs: list[Any] = list(args.spec)
    if args.spec_file:
        loaded = json.loads(Path(args.spec_file).read_text(encoding="utf-8"))
        if not isinstance(loaded, list):
            parser.error("--spec-file must contain a JSON array")
        raw_specs.extend(loaded)
    if not raw_specs:
        parser.error("at least one --spec or --spec-file is required")
    specs = [parse_spec(raw) for raw in raw_specs]
    labels = [spec["label"] for spec in specs]
    if len(set(labels)) != len(labels):
        parser.error("spec labels must be unique")
    lines = load_evidence(args.evidence)
    if args.arms:
        wanted = set(args.arms)
        lines = [line for line in lines if line["arm"] in wanted]
    if args.limit:
        lines = lines[: args.limit]
    if not lines:
        parser.error("no evidence lines selected")

    runs: list[dict[str, Any]] = []
    for spec in specs:
        _logger.info("model compare run", label=spec["label"], model=spec["model"])
        runs.append(run_spec(lines, spec, extraction=args.extraction, max_tokens=args.max_tokens))

    table = compare(runs)
    report = {
        "run_metadata": {
            "evidence": str(args.evidence),
            "evidence_sha256": hashlib.sha256(Path(args.evidence).read_bytes()).hexdigest(),
            "extraction": args.extraction,
            "line_count": len(lines),
            "specs": specs,
            "notes": [
                "同一份冻结证据 + 同一判分，只换回答模型。",
                "embed=false 时 system 走 chat role；无 system 模板会丢弃它。"
                "embed=true 且 send_system_role=false 时仅使用 user 文本指令。",
                "检索口径在重放里不可用；official_score 为 null。",
            ],
        },
        "official_score": None,
        "table": table,
        "runs": runs,
    }
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    output.with_suffix(".md").write_text(markdown(table, runs), encoding="utf-8")
    _logger.info("model compare wrote results", json=str(output), runs=len(runs))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
