"""按请求体指纹缓存的本地生成：同一 prompt + 同一模型指纹 + 同一上限只生成一次。

模型与端点由调用方显式传入，避免与 :mod:`benchmarks.coding.public_solver` 互相导入。

结构化输出下的残缺载荷：Ollama 0.11.6 在 ``format`` 约束下，当某个字符串值（实测是
``replacement``）写得足够长时会在中途中止生成，返回 ``done=false`` 且没有 usage 统计的载荷。
同一个真实 prompt 上的实测边界：``num_predict`` 320 正常、352 起失败；换 seed、temperature、
``repeat_penalty``、``top_k`` 全部无效；``num_ctx`` 4096 / 8192 / 16384 无差别；给 ``replacement``
加 ``maxLength`` 600 及以下能返回完整可解析 JSON，700 仍失败。因此原样重发仍然失败之后，本模块
逐档收紧 ``replacement`` 的长度上限重试，并在返回载荷里记下用的是哪一档。

主路径的请求体不变：只有原样重发全部失败才会走收紧档，因此既有缓存与既有结果文件都不受影响。
"""

from __future__ import annotations

import copy
import hashlib
import json
import tempfile
from pathlib import Path
from typing import Any
from urllib.request import Request, urlopen

from dmsa.errors import DMSAError
from dmsa.observability.logging import get_logger

LOG = get_logger(__name__)
NUM_CTX = 4096
ATTEMPTS = 3
REPLACEMENT_CAPS = (600, 400, 200)
FALLBACK_KEY = "dmsa_schema_fallback"


def cap_replacement(schema: dict[str, Any], limit: int) -> dict[str, Any] | None:
    """给 schema 里每个名为 replacement 的字符串属性加 maxLength；没有这种属性时返回 None。"""
    found = False

    def walk(node: Any) -> Any:
        nonlocal found
        if isinstance(node, dict):
            out: dict[str, Any] = {}
            for key, value in node.items():
                if (
                    key == "replacement"
                    and isinstance(value, dict)
                    and value.get("type") == "string"
                ):
                    found = True
                    out[key] = {**value, "maxLength": limit}
                else:
                    out[key] = walk(value)
            return out
        if isinstance(node, list):
            return [walk(item) for item in node]
        return node

    capped = walk(copy.deepcopy(schema))
    return capped if found else None


def _body(prompt: str, model: str, schema: dict[str, Any], limit: int) -> bytes:
    """按请求体指纹缓存所需的字节串：采样参数与求解器保持一致。"""
    payload = {
        "model": model,
        "prompt": prompt,
        "stream": False,
        "think": False,
        "format": schema,
        "options": {"temperature": 0, "seed": 42, "num_ctx": NUM_CTX, "num_predict": limit},
    }
    return json.dumps(payload, ensure_ascii=False).encode()


def _attempt(url: str, body: bytes) -> dict[str, Any] | None:
    """发一次请求；缺少 usage 统计的载荷视为被中断的响应，返回 None。"""
    request = Request(url + "generate", data=body, headers={"Content-Type": "application/json"})
    with urlopen(request, timeout=360) as response:
        output = json.load(response)
    return output if "prompt_eval_count" in output else None


def generate(
    prompt: str,
    model_hash: str,
    cache: Path,
    limit: int,
    *,
    model: str,
    url: str,
    schema: dict[str, Any],
) -> tuple[str, dict[str, Any]]:
    """生成一次；原样重发仍缺 usage 时逐档收紧 replacement 长度上限。"""
    cache.mkdir(exist_ok=True, parents=True)
    ladder: list[tuple[str, dict[str, Any] | None]] = [("primary", None)]
    ladder += [(f"max_length_{cap}", cap_replacement(schema, cap)) for cap in REPLACEMENT_CAPS]
    tried: list[str] = []
    for label, capped in ladder:
        if label != "primary" and capped is None:
            continue
        active = schema if capped is None else capped
        body = _body(prompt, model, active, limit)
        key = hashlib.sha256(model_hash.encode() + body).hexdigest()
        saved = cache / (key + ".json")
        if saved.exists():
            cached = json.loads(saved.read_text("utf8"))
            if "prompt_eval_count" in cached:
                return key, cached
            # 只有 model/created_at/response/done 的载荷没有 usage 统计，必须重发。
            saved.unlink()
        output = None
        for attempt in range(1, (ATTEMPTS if label == "primary" else 1) + 1):
            output = _attempt(url, body)
            if output is not None:
                break
            LOG.warning("generation response lacks usage statistics", label=label, attempt=attempt)
        if output is None:
            tried.append(label)
            continue
        if label != "primary":
            output[FALLBACK_KEY] = label
        with tempfile.NamedTemporaryFile("w", dir=cache, delete=False, encoding="utf8") as stream:
            json.dump(output, stream)
        Path(stream.name).replace(saved)
        return key, output
    if tried == ["primary"]:
        raise DMSAError(f"generation response lacks usage statistics after {ATTEMPTS} attempts")
    raise DMSAError(
        f"generation response lacks usage statistics after {ATTEMPTS} attempts; "
        f"fallback ladder exhausted: {tried}"
    )
