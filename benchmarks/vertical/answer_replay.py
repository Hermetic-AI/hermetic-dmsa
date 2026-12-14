"""在**冻结证据**上重放回答层，用于分离"记忆 vs 模型"的贡献.

用法（证据来自 ``qa_cli --dump-evidence``）::

    .venv/Scripts/python.exe -m benchmarks.vertical.answer_replay \
        --evidence benchmarks/results/vertical-longmemeval-qa-v2-evidence.jsonl \
        --model qwen3:14b --base-url http://127.0.0.1:11434 --protocol ollama

    .venv/Scripts/python.exe -m benchmarks.vertical.answer_replay \
        --evidence ... --model gpt-4o-mini --base-url https://.../v1 --protocol openai

同一份证据、同一套判分，只换模型，因此准确率差异只能来自回答层。
边界声明：``official_score`` 恒为 ``None``；检索相关指标在重放里不可用（证据已冻结）。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import requests

from benchmarks.vertical.qa import (
    PREFERENCE_TYPE,
    SYSTEM_PROMPT,
    ask_ollama,
    build_prompt,
    extract_answer,
    score_answer,
)
from benchmarks.vertical.qa_metrics import aggregate
from benchmarks.vertical.scoring import rule_score
from dmsa.observability import get_logger, setup_logging

_logger = get_logger("benchmarks.vertical.answer_replay")

ChatCall = Callable[[str], dict[str, Any]]
REQUIRED_FIELDS = ("question_id", "question_type", "arm", "question", "gold_answer", "evidence")
_TAIL_MARKERS = ("final answer:", "answer:")
_THINK_END = ("</think>", "</thinking>", "<|end_of_thought|>")


def extract_answer_tail(raw: str) -> str:
    """从"先推理后给答案"的输出里取结论.

    OpenAI 兼容端点上的思考型模型常把预算花在推理上，答案在末尾：先丢掉
    ``<think>`` 段（取最后一个结束标记之后的内容），再找 ``Answer:`` /
    ``Final answer:`` 标记（取最后一次出现），否则取最后一个非空行。
    与 ``qa.extract_answer``（取首行）并列存在，便于在同一份证据上做口径对照。
    """
    text = str(raw).strip()
    if not text:
        return ""
    lowered = text.lower()
    for marker in _THINK_END:
        index = lowered.rfind(marker)
        if index >= 0:
            text = text[index + len(marker) :].strip()
            lowered = text.lower()
            break
    for marker in _TAIL_MARKERS:
        index = lowered.rfind(marker)
        if index >= 0:
            candidate = text[index + len(marker) :].strip()
            if candidate:
                return candidate.splitlines()[0].strip()
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return lines[-1] if lines else ""


def replay_line(
    line: dict[str, Any],
    chat: ChatCall,
    *,
    extraction: str = "first_line",
    force_answer: bool = False,
) -> dict[str, Any]:
    """对一条冻结证据重放回答层并判分；系统提示由 ``chat`` 闭包决定.

    ``force_answer`` 为真时，即使模型仍输出 UNKNOWN 也不记为弃答，而是按
    实际答案参与判分；用于分离"模型不会答"与"模型选择拒答"。
    """
    missing = [field for field in REQUIRED_FIELDS if field not in line]
    if missing:
        raise ValueError(f"evidence line missing fields: {missing}")
    if extraction not in ("first_line", "tail"):
        raise ValueError(f"unknown extraction: {extraction}")
    golds = line["gold_answer"]
    golds = [str(item) for item in (golds if isinstance(golds, list) else [golds])]
    evidence = str(line["evidence"])
    call = chat(build_prompt(str(line["question"]), evidence))
    raw = str(call.get("answer", ""))
    answer = extract_answer_tail(raw) if extraction == "tail" else extract_answer(raw)
    result: dict[str, Any] = {
        "answer": answer,
        "answer_raw": str(call.get("answer", "")),
        "abstained": (
            False if force_answer else answer.strip().upper().startswith("UNKNOWN")
        ),
        "coverage": None,
        "seconds": call.get("seconds"),
        "prompt_tokens": call.get("prompt_tokens"),
        "eval_tokens": call.get("eval_tokens"),
        "evidence_chars": len(evidence),
        "evidence_recall": None,
        **score_answer(answer, golds),
    }
    if line["question_type"] == PREFERENCE_TYPE:
        preference_answer = raw if not result["abstained"] else answer
        result["preference"] = {"rule": rule_score(preference_answer, golds[0] if golds else "")}
        result["preference"]["answer_field"] = (
            "answer_raw" if not result["abstained"] else "answer"
        )
    return result


def load_evidence(path: str | Path) -> list[dict[str, Any]]:
    """读取证据 JSONL；兼容 Windows PowerShell 写出的 UTF-8 BOM."""
    lines = Path(path).read_text(encoding="utf-8-sig").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def ask_openai(
    base_url: str,
    model: str,
    prompt: str,
    *,
    api_key: str,
    system: str | None = SYSTEM_PROMPT,
    num_predict: int = 512,
    stop: list[str] | None = None,
    timeout: int = 600,
    disable_thinking: bool = True,
) -> dict[str, Any]:
    """调用 OpenAI 兼容 ``/chat/completions``.

    思考型模型在 OpenAI 协议下没有 ``think: false`` 开关，会把预算耗在推理上；
    因此默认给更大的 ``max_tokens``，并尽力下发 ``chat_template_kwargs``
    （vLLM/SGLang 支持，其它服务端会忽略）。
    """
    started = time.time()
    messages: list[dict[str, str]] = [{"role": "user", "content": prompt}]
    if system is not None:
        messages.insert(0, {"role": "system", "content": system})
    payload: dict[str, Any] = {
        "model": model,
        "temperature": 0.0,
        "max_tokens": num_predict,
        "messages": messages,
    }
    if stop:
        payload["stop"] = stop
    if disable_thinking:
        payload["chat_template_kwargs"] = {"enable_thinking": False}
    response = requests.post(
        f"{base_url.rstrip('/')}/chat/completions",
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        json=payload,
        timeout=timeout,
    )
    response.raise_for_status()
    body = response.json()
    usage = body.get("usage") or {}
    choice = (body.get("choices") or [{}])[0]
    message = choice.get("message") or {}
    return {
        "answer": str(message.get("content") or "").strip(),
        "seconds": round(time.time() - started, 2),
        "prompt_tokens": usage.get("prompt_tokens"),
        "eval_tokens": usage.get("completion_tokens"),
        "finish_reason": choice.get("finish_reason"),
        "reasoning_chars": len(str(message.get("reasoning_content") or "")),
    }


def main() -> int:
    """解析参数、逐条重放回答层并落盘."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence", required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--base-url", default="http://127.0.0.1:11434")
    parser.add_argument("--protocol", choices=("ollama", "openai"), default="ollama")
    parser.add_argument("--api-key-env", default="DMSA_BENCH_API_KEY")
    parser.add_argument("--arms", nargs="+", default=None, help="只重放这些臂")
    parser.add_argument(
        "--extraction",
        choices=("first_line", "tail"),
        default="first_line",
        help="答案抽取口径：first_line 与主评测一致；tail 适配思考型模型",
    )
    parser.add_argument(
        "--max-tokens",
        type=int,
        default=0,
        help="0 表示按协议默认（ollama 128 / openai 512）",
    )
    parser.add_argument("--limit", type=int, default=0, help="0 表示全部")
    parser.add_argument("--output", default="benchmarks/results/vertical-answer-replay.json")
    parser.add_argument("--progress-every", type=int, default=25)
    args = parser.parse_args()
    setup_logging(level="INFO", fmt="text")

    lines = load_evidence(args.evidence)
    if args.arms:
        wanted = set(args.arms)
        lines = [line for line in lines if line["arm"] in wanted]
    if args.limit:
        lines = lines[: args.limit]
    if not lines:
        parser.error("no evidence lines selected")

    api_key = ""
    if args.protocol == "openai":
        import os

        api_key = os.environ.get(args.api_key_env, "")
        if not api_key:
            parser.error(f"{args.api_key_env} is required for --protocol openai")

    max_tokens = args.max_tokens or (512 if args.protocol == "openai" else 128)

    def chat(prompt: str) -> dict[str, Any]:
        if args.protocol == "openai":
            return ask_openai(
                args.base_url, args.model, prompt, api_key=api_key, num_predict=max_tokens
            )
        return ask_ollama(args.base_url, args.model, prompt, num_predict=max_tokens)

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
            row["arms"][str(line["arm"])] = replay_line(
                line, chat, extraction=args.extraction
            )
        except Exception as exc:  # 单条失败不终止整轮
            errors.append({"question_id": key, "arm": str(line["arm"]), "error": str(exc)[:200]})
            _logger.warning("replay failed", question_id=key, arm=line["arm"], error=str(exc)[:160])
        if args.progress_every and index % args.progress_every == 0:
            _logger.info(
                "answer replay progress",
                done=index,
                total=len(lines),
                errors=len(errors),
                seconds=round(time.time() - started, 1),
            )

    arms = tuple(sorted({str(line["arm"]) for line in lines}))
    row_list = list(rows.values())
    report = {
        "run_metadata": {
            "evidence": str(args.evidence),
            "evidence_sha256": hashlib.sha256(Path(args.evidence).read_bytes()).hexdigest(),
            "model": args.model,
            "protocol": args.protocol,
            "base_url": args.base_url,
            "extraction": args.extraction,
            "max_tokens": max_tokens,
            "arms": list(arms),
            "line_count": len(lines),
            "record_count": len(row_list),
            "error_count": len(errors),
            "wall_seconds": round(time.time() - started, 1),
            "notes": [
                "证据已冻结：同一份证据只换回答模型，差异只来自回答层。",
                "检索相关指标（evidence_recall / abstain 口径）在重放里不可用。",
                "official_score 为 null：本结果不是任何官方或竞赛成绩。",
            ],
        },
        "official_score": None,
        "metrics": aggregate(row_list, arms),
        "errors": errors,
        "rows": row_list,
    }
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    _logger.info("answer replay wrote results", json=str(output), records=len(row_list))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
