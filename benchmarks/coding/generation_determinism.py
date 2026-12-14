"""实测本地解题器的生成是否可复现：同一 prompt 重复多次，比较回答、token 数与解析出的编辑。

上一轮的配对结论（例如 first512 臂的 passed 从 0 变 2）都建立在「每个臂只生成一次」之上。本模块
先验证这个前提：把历史回答缓存里的 prompt 逐 token 还原（用本地 Ollama 的词表重建 tokenizer，并
确认 ``encode(decode(context[:prompt_eval_count])) == context[:prompt_eval_count]``），再用与
:func:`benchmarks.coding.public_solver._generate` 完全一致的请求体重复发送，记录回答是否逐字一致。

只读历史缓存，不写任何已有结果文件，也不写新的回答缓存；唯一的外部依赖是本地 Ollama（生成与
``/api/show``、``/api/tags``、``/api/ps``）。模型服务不可用时整轮记为 ``skipped`` 并落盘原因。
"""

from __future__ import annotations

import argparse
import json
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from benchmarks.coding.budget_contract import NUM_CTX
from benchmarks.coding.prompt_recovery import codec, parse_edits
from benchmarks.coding.public_replay import digest
from benchmarks.coding.public_solver import MODEL, URL
from benchmarks.coding.statement_edits import SCHEMA
from dmsa.observability.logging import get_logger

LOG = get_logger(__name__)
FILLER = "def f(x):\n    return x + 1\n" * 420
VARIANTS: tuple[tuple[str, dict[str, int], str], ...] = (
    ("baseline", {}, ""),
    ("num_batch_512", {"num_batch": 512}, ""),
    ("cold_flush", {}, "short"),
    ("deep_flush", {}, "deep"),
)


def api(path: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    """调用本地 Ollama 的只读或生成接口。"""
    if payload is None:
        with urllib.request.urlopen(URL + path, timeout=30) as response:
            return json.load(response)
    body = json.dumps(payload, ensure_ascii=False).encode()
    request = urllib.request.Request(
        URL + path, data=body, headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(request, timeout=900) as response:
        return json.load(response)


def model_state() -> dict[str, Any]:
    """记录当前模型指纹、修改时间与处理器占用，作为可复现性判断的上下文。"""
    tags = api("tags")["models"]
    entry = next((m for m in tags if m["name"] == MODEL), None)
    running = next((m for m in api("ps").get("models", []) if m["name"] == MODEL), None)
    return {
        "model_name": MODEL,
        "digest": entry["digest"] if entry else None,
        "modified_at": entry.get("modified_at") if entry else None,
        "size": entry.get("size") if entry else None,
        "quantization": (entry.get("details") or {}).get("quantization_level") if entry else None,
        "loaded": bool(running),
        "size_vram": running.get("size_vram") if running else None,
    }


def select(cache: Path, tokenizer: Any, count: int) -> list[tuple[str, dict[str, Any]]]:
    """按 key 排序挑出已完成且非空的 prompt，保证选择本身可复现。"""
    picked: list[tuple[str, dict[str, Any]]] = []
    for path in sorted(cache.glob("*.json")):
        entry = json.loads(path.read_text("utf8"))
        context = entry.get("context") or []
        tokens = int(entry.get("prompt_eval_count") or 0)
        if entry.get("done_reason") != "stop" or not context or tokens <= 0:
            continue
        if not 60 < int(entry.get("eval_count") or 0) < 240:
            continue
        picked.append((path.stem, entry))
        if len(picked) == count:
            break
    return picked


def prompt_of(entry: dict[str, Any], tokenizer: Any) -> tuple[str, bool]:
    """还原 prompt 正文，并返回 token 级往返是否一致。"""
    tokens = int(entry["prompt_eval_count"])
    prompt = tokenizer.decode(entry["context"][:tokens])
    return prompt, tokenizer.encode(prompt).ids == entry["context"][:tokens]


def generate(prompt: str, limit: int, extra: dict[str, int]) -> dict[str, Any]:
    """发送一次与解题器完全一致的生成请求。"""
    payload = {
        "model": MODEL,
        "prompt": prompt,
        "stream": False,
        "think": False,
        "format": SCHEMA,
        "options": {
            "temperature": 0,
            "seed": 42,
            "num_ctx": NUM_CTX,
            "num_predict": limit,
            **extra,
        },
    }
    return api("generate", payload)


def flush(tag: object, mode: str) -> None:
    """挤掉前缀缓存：short 用一条首 token 不同的短请求，deep 用填满上下文的长请求。

    ``tag`` 必须让每次调用的首 token 序列都不同，否则 flush 自己会命中前缀缓存，状态就不再一致。
    """
    prompt = f"flush-{tag} " + ("x" * 8 if mode == "short" else FILLER)
    api(
        "generate",
        {
            "model": MODEL,
            "prompt": prompt,
            "stream": False,
            "think": False,
            "options": {"temperature": 0, "seed": 42, "num_ctx": NUM_CTX, "num_predict": 1},
        },
    )


def common_prefix(left: str, right: str) -> int:
    """两段文本的公共前缀长度，用来定位分歧出现的位置。"""
    for index, (a, b) in enumerate(zip(left, right, strict=False)):
        if a != b:
            return index
    return min(len(left), len(right))


def probe(
    key: str,
    entry: dict[str, Any],
    tokenizer: Any,
    limit: int,
    repeats: int,
    extra: dict[str, int],
    mode: str = "",
) -> dict[str, Any]:
    """对同一个 prompt 重复生成，记录每次的回答指纹与解析结果。"""
    prompt, roundtrip = prompt_of(entry, tokenizer)
    runs: list[dict[str, Any]] = []
    for index in range(repeats):
        if mode:
            flush(index, mode)
        output = generate(prompt, limit, extra)
        response = str(output.get("response", ""))
        parseable, edits = parse_edits(response)
        runs.append(
            {
                "index": index,
                "response_digest": digest(response),
                "response_chars": len(response),
                "prompt_eval_count": output.get("prompt_eval_count"),
                "eval_count": output.get("eval_count"),
                "done_reason": output.get("done_reason"),
                "json_parseable": parseable,
                "edits": [
                    {
                        "file": str(item.get("file", "")),
                        "first": item.get("first"),
                        "last": item.get("last"),
                        "replacement_digest": digest(str(item.get("replacement", ""))),
                    }
                    for item in edits
                ],
                "response": response,
            }
        )
    responses = [run["response"] for run in runs]
    edit_sets = {digest(run["edits"]) for run in runs}
    return {
        "prompt_hash": key,
        "prompt_tokens": int(entry["prompt_eval_count"]),
        "token_roundtrip": roundtrip,
        "historical_response_digest": digest(str(entry.get("response", ""))),
        "historical_eval_count": entry.get("eval_count"),
        "runs": runs,
        "summary": {
            "repeats": repeats,
            "distinct_responses": len({run["response_digest"] for run in runs}),
            "distinct_eval_counts": len({run["eval_count"] for run in runs}),
            "distinct_edit_sets": len(edit_sets),
            "identical_to_historical": sum(
                1
                for run in runs
                if run["response_digest"] == digest(str(entry.get("response", "")))
            ),
            "common_prefix_chars_first_two": common_prefix(responses[0], responses[1])
            if len(responses) > 1
            else len(responses[0]),
            "response_chars_first_two": [len(responses[0]), len(responses[1])]
            if len(responses) > 1
            else [len(responses[0])],
        },
    }


def main() -> None:
    """重复生成同一批历史 prompt，落盘可复现性诊断。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--prompts", type=int, default=3)
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--limit", type=int, default=256)
    parser.add_argument("--variants", default="")
    args = parser.parse_args()
    chosen = [name for name in args.variants.split(",") if name] or [v[0] for v in VARIANTS]
    base = {
        "purpose": "同一 prompt 重复生成是否逐字一致",
        "historical_cache": str(args.cache),
        "num_ctx": NUM_CTX,
        "num_predict": args.limit,
        "repeats": args.repeats,
        "prompts": args.prompts,
        "variants": chosen,
    }
    try:
        state = model_state()
        tokenizer = codec(MODEL)
    except (urllib.error.URLError, OSError, KeyError, ValueError, StopIteration) as exc:
        payload = {
            **base,
            "status": "skipped: 模型服务不可用",
            "reason": f"{type(exc).__name__}: {exc}",
        }
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf8")
        LOG.info("generation determinism probe skipped", reason=payload["reason"])
        return
    picked = select(args.cache, tokenizer, args.prompts)
    variants = []
    for name, extra, mode in VARIANTS:
        if name not in chosen:
            continue
        cases = [
            probe(key, entry, tokenizer, args.limit, args.repeats, extra, mode)
            for key, entry in picked
        ]
        variants.append(
            {
                "name": name,
                "options": extra,
                "flush": mode,
                "prompts": cases,
                "reproducible_prompts": sum(
                    1 for case in cases if case["summary"]["distinct_responses"] == 1
                ),
                "prompt_count": len(cases),
            }
        )
        LOG.info(
            "generation determinism variant completed",
            variant=name,
            reproducible=variants[-1]["reproducible_prompts"],
            prompts=len(cases),
        )
    output = {
        **base,
        "model": state,
        "variants": variants,
        "caveats": (
            "token_roundtrip 为真表示还原出的 prompt 与历史请求逐 token 一致，因此回答差异不能归因"
            "于 prompt 还原；identical_to_historical 为 0 表示当前模型无法复现历史回答。"
        ),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf8")
    LOG.info("generation determinism probe written", output=str(args.output))


if __name__ == "__main__":
    main()
