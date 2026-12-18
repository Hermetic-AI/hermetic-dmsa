"""统一答题、评分及单题生命周期。"""

from __future__ import annotations

import asyncio
import os
import time
from collections.abc import Awaitable, Callable
from typing import Any

import httpx

from benchmarks.comparison.adapters import ServiceAdapter, adapter
from benchmarks.vertical.cjk import score_answer
from dmsa.console.comparison.config import base_url, clean
from dmsa.console.comparison.store import Json, encode, uid
from dmsa.errors import ConsoleError


async def chat(
    client: httpx.AsyncClient, model: str, instruction: str, data: Json, usage: Json
) -> str:
    """只使用部署方配置的 OpenAI 兼容端点。"""
    url = base_url(os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1"))
    key = os.environ.get("OPENAI_API_KEY", "")
    qwen = "qwen3" in model.lower()
    if qwen:
        instruction += " /no_think"
    response = await client.post(
        url + "/chat/completions",
        headers={"Authorization": "Bearer " + key} if key else {},
        json={
            "model": model,
            "temperature": 0,
            "messages": [
                {"role": "system", "content": instruction},
                {"role": "user", "content": encode(data)},
            ],
        },
    )
    response.raise_for_status()
    obj = response.json()
    stats = obj.get("usage") or {}
    for part in ("prompt", "completion"):
        usage[part] += int(stats.get(part + "_tokens", 0))
    total = stats.get("total_tokens")
    if total is None and "prompt_tokens" in stats and "completion_tokens" in stats:
        total = stats["prompt_tokens"] + stats["completion_tokens"]
    usage["total"] = (
        None if total is None or usage["total"] is None else usage["total"] + int(total)
    )
    content = obj["choices"][0]["message"]["content"]
    if not isinstance(content, str):
        raise ConsoleError("invalid model response")
    if qwen and content.lstrip().startswith("<think>"):
        content = content.partition("</think>")[2]
    if not content.strip():
        raise ConsoleError("empty model response")
    return str(clean(content.strip(), (key,)))


async def score(
    client: httpx.AsyncClient, cfg: Json, case: Json, hits: list[str], timing: Json
) -> Json:
    """答题模型看不到金标，无模型时用首条检索结果作为预测。"""
    usage: Json = {"prompt": 0, "completion": 0, "total": 0}
    question = case["query"]
    gold = case["ground_truth"]
    references = [str(x) for x in gold] if isinstance(gold, list) else [str(gold)]
    start = time.perf_counter()
    prediction = hits[0] if hits else ""
    if cfg.get("answer_model"):
        prediction = await chat(
            client,
            cfg["answer_model"],
            "Answer the question using only memories.",
            {"query": question, "memories": hits},
            usage,
        )
    timing["answer"] = elapsed(start)
    judge = None
    start = time.perf_counter()
    if cfg.get("judge_model"):
        value = await chat(
            client,
            cfg["judge_model"],
            "Does the prediction answer the question per any reference? Return only 0 or 1.",
            {"query": question, "prediction": prediction, "references": references},
            usage,
        )
        if value.strip() not in ("0", "1"):
            raise ConsoleError("invalid judge output")
        judge = float(value.strip())
    elif cfg.get("judge") == "exact_match":
        judge = float(prediction.strip().casefold() in {r.strip().casefold() for r in references})
    timing["judge"] = elapsed(start)
    return {
        "prediction": prediction,
        "token_usage": usage,
        "scores": {"f1": score_answer(prediction, references)["f1"], "judge": judge},
    }


def elapsed(start: float) -> float:
    """单调时钟毫秒差。"""
    return round((time.perf_counter() - start) * 1000, 3)


async def evaluate(
    config: Json, case: Json, ns: str, evaluator: Json, dry: bool = False, retry: bool = False
) -> Json:
    """失败仍清理，重跑先清理可能中断的同名空间。"""
    params = {"top_k": 5, **config["default_params"]}
    steps: list[Json] = []
    timing: Json = {}
    hits: list[str] = []
    stage = "connect"
    result: Json = {"namespace": ns, "timing_ms": timing, "status": "failed", "error_message": None}
    async with httpx.AsyncClient(timeout=params.get("timeout_sec", 30), trust_env=False) as client:
        memory = adapter(config, client)

        async def step(name: str, action: Callable[[], Awaitable[Any]]) -> Any:
            nonlocal stage
            stage = name
            start = time.perf_counter()
            memory.raw = None
            ok = False
            try:
                value = await action()
                ok = True
                return value
            finally:
                timing[name] = elapsed(start)
                if dry:
                    steps.append(
                        {
                            "step": name,
                            "ok": ok,
                            "elapsed_ms": timing[name],
                            "result": memory.raw if ok else None,
                        }
                    )

        try:
            if retry and (
                config["adapter_type"] == "http_custom" or isinstance(memory, ServiceAdapter)
            ):
                await step("pre_reset", lambda: memory.reset(ns))
            turns = []
            for session in case["sessions"]:
                if isinstance(session, dict):
                    session = session.get("turns", session.get("messages", session))
                turns.extend(session if isinstance(session, list) else [session])
            await step("ingest", lambda: memory.ingest(ns, turns, {"case_id": case["case_id"]}))
            await asyncio.sleep(params.get("ingest_wait_ms", 0) / 1000)
            hits = await step("search", lambda: memory.search(ns, case["query"], params))
            encode(hits)
            result["retrieved_memories"] = hits
            if not dry:
                stage = "evaluate"
                result.update(await score(client, evaluator, case, hits, timing))
            result["status"] = "success"
        except Exception as exc:
            result["error_message"] = stage + (
                " timeout" if isinstance(exc, httpx.TimeoutException) else " failed"
            )
        finally:
            try:
                await step("reset", lambda: memory.reset(ns))
            except Exception:
                result.update(status="failed", error_message="reset failed")
            finally:
                if isinstance(memory, ServiceAdapter):
                    memory.backend.close()
    if dry:
        return {
            "ok": result["status"] == "success",
            "namespace": ns,
            "steps": steps,
            "memories": hits,
            "error_message": result["error_message"],
        }
    return result


async def probe(config: Json) -> Json:
    """试跑只用合成样本。"""
    sample = {
        "case_id": "probe",
        "sessions": [{"role": "user", "content": "My city is Paris."}],
        "query": "What is my city?",
    }
    return await evaluate(config, sample, uid("dry"), {}, dry=True)
