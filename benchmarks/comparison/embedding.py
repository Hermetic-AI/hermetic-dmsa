"""严格本机向量组。指纹覆盖实际权重、模板与维度，禁止退回词面。"""

from __future__ import annotations

import hashlib
import math
from collections.abc import Sequence
from functools import lru_cache
from pathlib import Path
from typing import Any

import httpx

from dmsa.errors import ConsoleError
from dmsa.local_config import evaluation_defaults

_LOCAL = evaluation_defaults()
OLLAMA = _LOCAL.ollama
ROOT = Path(_LOCAL.onnx_dir).expanduser()
WEIGHTS = "6d0ea863f78b4a84afa3c7fcba1ec341572b5e28121aef77b7092b1dfdf679c7"
TOKENIZER = "def76fb086971c7867b829c23a26261e38d9d74e02139253b38aeb9df8b4b50a"
INSTRUCT = "Instruct: Retrieve conversation evidence relevant to the user's question.\nQuery: "
CHAT = "dmsa-eval-qwen3:8b-ctx16k"


@lru_cache(maxsize=1)
def _onnx() -> tuple[Any, Any]:
    import onnxruntime as ort  # type: ignore[import-untyped]
    from tokenizers import Tokenizer

    for name, checksum in (("tokenizer.json", TOKENIZER), ("model_int8.onnx", WEIGHTS)):
        with (ROOT / name).open("rb") as stream:
            h = hashlib.sha256()
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                h.update(block)
            if h.hexdigest() != checksum:
                raise ConsoleError("unexpected ONNX weights")
    options = ort.SessionOptions()
    options.intra_op_num_threads = 4
    return (
        Tokenizer.from_file(str(ROOT / "tokenizer.json")),
        ort.InferenceSession(
            str(ROOT / "model_int8.onnx"), options, providers=["CPUExecutionProvider"]
        ),
    )


def _encode(text: str) -> list[float]:
    import numpy as np

    tok, session = _onnx()
    ids = np.asarray([tok.encode(text).ids], dtype=np.int64)
    if not 0 < ids.size <= 4096:
        raise ConsoleError("invalid embedding input length")
    args = {
        "input_ids": ids,
        "attention_mask": np.ones_like(ids),
        "position_ids": np.arange(ids.size, dtype=np.int64)[None, :],
    }
    for item in session.get_inputs()[3:]:
        args[item.name] = np.empty((1, 8, 0, 128), dtype=np.float32)
    last = session.run(["last_hidden_state"], args)[0][0, -1]
    return list(last.astype(float) / float(np.linalg.norm(last)))


def model_tag(profile: str) -> str:
    """固定本地别名。"""
    return "nomic-embed-text:latest" if profile.startswith("nomic") else "qwen3-embedding:0.6b"


def digest(tag: str, timeout: int) -> str:
    """按全名锁定本机运行的版本。"""
    with httpx.Client(trust_env=False, timeout=timeout) as client:
        models = client.get(OLLAMA + "/api/tags").raise_for_status().json()["models"]
    for model in models:
        if model["name"] == tag and model["digest"]:
            return str(model["digest"])
    raise ConsoleError("missing local model")


class LocalEmbedding:
    """记录本次写入和查询成功编码的数量。"""

    def __init__(self, profile: str, timeout: int) -> None:
        """根据别名绑定本地模型，不允许用户输入端点。"""
        self.profile = profile
        self.timeout = timeout
        self.dimension = 768 if profile.startswith("nomic") else 1024
        if profile == "qwen3-onnx":
            _onnx()
            tag = WEIGHTS + TOKENIZER
        else:
            tag = digest(model_tag(profile), timeout)
        self.document = "search_document: " if profile == "nomic-prefix" else ""
        self.query = (
            INSTRUCT if profile.startswith("qwen") else ("search_query: " if self.document else "")
        )
        self.fingerprint = hashlib.sha256(
            repr((profile, tag, self.document, self.query, self.dimension)).encode()
        ).hexdigest()
        self.documents = 0
        self.queries = 0

    def _vectors(self, inputs: list[str]) -> list[list[float]]:
        if self.profile == "qwen3-onnx":
            rows = [_encode(t) for t in inputs]
        else:
            with httpx.Client(trust_env=False, timeout=self.timeout) as client:
                data = (
                    client.post(
                        OLLAMA + "/v1/embeddings",
                        json={"model": model_tag(self.profile), "input": inputs},
                    )
                    .raise_for_status()
                    .json()["data"]
                )
            if [r["index"] for r in data] != list(range(len(inputs))):
                raise ConsoleError("missing or unordered vectors")
            rows = [r["embedding"] for r in data]
        for row in rows:
            if (
                len(row) != self.dimension
                or not any(row)
                or not all(not isinstance(v, bool) and math.isfinite(v) for v in row)
            ):
                raise ConsoleError("invalid embedding")
        return rows

    def embed_batch(self, texts: Sequence[str]) -> list[list[float]]:
        """文档逐批严格校验。"""
        result = []
        for i in range(0, len(texts), 16):
            result.extend(self._vectors([self.document + t for t in texts[i : i + 16]]))
        self.documents += len(result)
        return result

    def embed_query(self, text: str) -> list[float]:
        """查询与文档使用各自的指令。"""
        row = self._vectors([self.query + text])[0]
        self.queries += 1
        return row
