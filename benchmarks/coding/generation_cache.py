"""按请求体指纹缓存的本地生成：同一 prompt + 同一模型指纹 + 同一上限只生成一次。

模型与端点由调用方显式传入，避免与 :mod:`benchmarks.coding.public_solver` 互相导入。
"""

from __future__ import annotations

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
    """生成一次；缺少 usage 统计的载荷视为被中断的响应，丢弃后重发。"""
    payload = {
        "model": model,
        "prompt": prompt,
        "stream": False,
        "think": False,
        "format": schema,
        "options": {"temperature": 0, "seed": 42, "num_ctx": NUM_CTX, "num_predict": limit},
    }
    body = json.dumps(payload, ensure_ascii=False).encode()
    key = hashlib.sha256(model_hash.encode() + body).hexdigest()
    cache.mkdir(exist_ok=True, parents=True)
    saved = cache / (key + ".json")
    if saved.exists():
        cached = json.loads(saved.read_text("utf8"))
        if "prompt_eval_count" in cached:
            return key, cached
        # 只有 model/created_at/response/done 的载荷没有 usage 统计，必须重发。
        saved.unlink()
    output: dict[str, Any] = {}
    for attempt in range(1, ATTEMPTS + 1):
        request = Request(url + "generate", data=body, headers={"Content-Type": "application/json"})
        with urlopen(request, timeout=360) as response:
            output = json.load(response)
        if "prompt_eval_count" in output:
            break
        LOG.warning("generation response lacks usage statistics", attempt=attempt, key=key[:12])
    else:
        raise DMSAError(f"generation response lacks usage statistics after {ATTEMPTS} attempts")
    with tempfile.NamedTemporaryFile("w", dir=cache, delete=False, encoding="utf8") as stream:
        json.dump(output, stream)
    Path(stream.name).replace(saved)
    return key, output
