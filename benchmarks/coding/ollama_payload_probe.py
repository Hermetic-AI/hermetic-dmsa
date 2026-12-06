"""定位 Ollama 在结构化输出下返回残缺载荷的触发条件。

为什么需要它：预算消融的补窗臂在 humanize 上有 4 行记为 ``incomplete_generation``，需要确认
这是环境缺陷还是装包问题。本模块用同一个真实 prompt 逐个变体请求 ``/api/generate``，只记录
usage 是否存在、``done``、``done_reason`` 与回答字符数；不改任何既有结果文件，也不写入回答缓存。
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
from pathlib import Path
from typing import Any
from urllib.request import Request, urlopen

from benchmarks.coding import budget_ablation, public_solver
from benchmarks.coding.budget_inputs import HISTORY
from benchmarks.coding.frozen_ablation import FACTORIAL, POLICIES, build_plan, load
from benchmarks.coding.public_replay import codec, digest
from benchmarks.coding.statement_edits import SCHEMA
from dmsa.errors import DMSAError
from dmsa.observability.logging import get_logger

LOG = get_logger(__name__)

ARM = "ev512_out512_window"
PROJECT = "humanize"
NOISE = "noisy"
TIMEOUT = 360

VARIANTS: tuple[dict[str, Any], ...] = (
    {"name": "schema_predict_512", "num_predict": 512},
    {"name": "schema_predict_512_stream", "num_predict": 512, "stream": True},
    {"name": "schema_predict_512_no_think", "num_predict": 512, "think": None},
    {"name": "schema_predict_512_ctx_8192", "num_predict": 512, "num_ctx": 8192},
    {"name": "no_format_predict_512", "num_predict": 512, "schema": False},
    {"name": "no_format_predict_512_stream", "num_predict": 512, "schema": False, "stream": True},
    {"name": "schema_predict_384", "num_predict": 384},
    {"name": "schema_predict_256", "num_predict": 256},
    {"name": "schema_predict_512_maxlen_600", "num_predict": 512, "max_length": 600},
    {"name": "schema_predict_512_maxlen_610", "num_predict": 512, "max_length": 610},
    {"name": "schema_predict_512_maxlen_620", "num_predict": 512, "max_length": 620},
    {"name": "schema_predict_512_maxlen_700", "num_predict": 512, "max_length": 700},
)


def _capped(schema: dict[str, Any], limit: int) -> dict[str, Any]:
    """给 replacement 加 maxLength；用于测「字符串长度是不是中止条件」。"""
    out = copy.deepcopy(schema)
    out["properties"]["edits"]["items"]["properties"]["replacement"]["maxLength"] = limit
    return out


def _payload(
    prompt: str, model: str, variant: dict[str, Any], schema: dict[str, Any] = SCHEMA
) -> dict[str, Any]:
    """按变体组装请求体；除变体声明的字段外，采样参数与求解器完全一致。"""
    active = schema if variant.get("schema", True) else None
    cap = variant.get("max_length")
    if active is not None and cap is not None:
        active = _capped(active, int(cap))
    payload: dict[str, Any] = {
        "model": model,
        "prompt": prompt,
        "stream": bool(variant.get("stream")),
        "format": active,
        "options": {
            "temperature": 0,
            "seed": 42,
            "num_ctx": int(variant.get("num_ctx", 4096)),
            "num_predict": int(variant["num_predict"]),
        },
    }
    think = variant.get("think", False)
    if think is not None:
        payload["think"] = think
    return payload


def _request(url: str, payload: dict[str, Any]) -> dict[str, Any]:
    """发一次请求并归一化结果；流式与非流式都只取元数据。"""
    body = json.dumps(payload, ensure_ascii=False).encode()
    request = Request(url + "generate", data=body, headers={"Content-Type": "application/json"})
    with urlopen(request, timeout=TIMEOUT) as response:
        raw = response.read()
    if payload["stream"]:
        chunks: list[str] = []
        final: dict[str, Any] = {}
        lines = 0
        for line in raw.splitlines():
            text = line.strip()
            if not text:
                continue
            lines += 1
            item = json.loads(text)
            if item.get("response"):
                chunks.append(str(item["response"]))
            if item.get("done"):
                final = item
        output = {**final, "response": "".join(chunks)}
    else:
        output = json.loads(raw)
        lines = 1
    return {
        "has_usage": "prompt_eval_count" in output,
        "prompt_eval_count": output.get("prompt_eval_count"),
        "eval_count": output.get("eval_count"),
        "done": output.get("done"),
        "done_reason": output.get("done_reason"),
        "response_chars": len(str(output.get("response", ""))),
        "error": output.get("error"),
        "stream_lines": lines,
    }


def _capture_prompt(
    pilot: Path, confirmation: Path, experiment: Path, arm: str = ARM
) -> dict[str, Any]:
    """重放指定臂在 humanize 上的求解路径，只抓取真实 prompt 与 schema，不产生回答。"""
    labs = [pilot.resolve(), confirmation.resolve()]
    history = load(HISTORY)
    plan = build_plan(labs, history["model"])
    plan_hash = digest([history["model"], plan, POLICIES, sorted(FACTORIAL)])
    if plan_hash != history["plan_sha256"]:
        raise DMSAError("recomputed plan fingerprint differs from history")
    item = next(
        row
        for row in plan
        if row["factorial"] and row["project"] == PROJECT and row["noise"] == NOISE
    )
    captured: dict[str, Any] = {}

    def capture(prompt, model_hash, cache, limit, *, model, url, schema):
        """记录 prompt 与参数后按失败返回，让 execute 走 incomplete 分支。"""
        captured.update(
            {"prompt": prompt, "limit": limit, "model": model, "url": url, "schema": schema}
        )
        raise DMSAError("prompt captured for payload diagnosis")

    original = public_solver.generate
    public_solver.generate = capture
    try:
        row = budget_ablation.execute(
            item, labs, codec(), public_solver.version(), experiment, arm, 0, "deep"
        )
    finally:
        public_solver.generate = original
    if row["status"] != "incomplete_generation":
        raise DMSAError(f"expected capture to fail generation, got {row['status']}")
    return {
        "prompt": str(captured["prompt"]),
        "model": str(captured["model"]),
        "url": str(captured["url"]),
        "schema": captured["schema"],
        "arm": arm,
        "project": PROJECT,
        "noise": NOISE,
        "plan_sha256": plan_hash,
    }


def run(
    output: Path, pilot: Path, confirmation: Path, experiment: Path, arm: str = ARM
) -> dict[str, Any]:
    """抓取 prompt、跑完变体对照并写入新的结果文件。"""
    captured = _capture_prompt(pilot, confirmation, experiment, arm)
    prompt = captured["prompt"]
    schema = captured["schema"]
    rows = []
    for variant in VARIANTS:
        payload = _payload(prompt, captured["model"], variant, schema)
        result = _request(captured["url"], payload)
        rows.append({"variant": variant["name"], **result})
        LOG.info("payload variant probed", variant=variant["name"], has_usage=result["has_usage"])
    payload_out: dict[str, Any] = {
        "purpose": "定位结构化输出下 Ollama 返回残缺载荷（无 usage、done=false）的触发条件",
        "scope": "同一个真实 prompt 的传输与参数变体对照；不写入回答缓存，不改既有结果",
        "model": captured["model"],
        "model_digest": public_solver.version(),
        "arm": captured["arm"],
        "project": captured["project"],
        "noise": captured["noise"],
        "plan_sha256": captured["plan_sha256"],
        "prompt_chars": len(prompt),
        "prompt_sha256": hashlib.sha256(prompt.encode()).hexdigest(),
        "variants": rows,
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(payload_out, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    return payload_out


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--pilot", type=Path, required=True)
    parser.add_argument("--confirmation", type=Path, required=True)
    parser.add_argument("--experiment", type=Path, required=True)
    parser.add_argument("--arm", default=ARM)
    args = parser.parse_args()
    run(args.output.resolve(), args.pilot, args.confirmation, args.experiment, args.arm)
