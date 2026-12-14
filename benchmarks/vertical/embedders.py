"""垂直评测用的稠密嵌入器（对接 text-embeddings-inference）.

只实现 DMSA ``Embedder`` 协议：``dimension`` + ``embed_batch`` + ``fingerprint``。
端点走 TEI 的 OpenAI 兼容 ``/v1/embeddings``；按 TEI 的批量与 token 预算自行分批，
避免 ``max_batch_tokens`` / ``max_client_batch_size`` 触发 413。

配置（环境变量，均可被构造参数覆盖）：

- ``DMSA_BENCH_EMBEDDING_BASE_URL``：默认 ``http://127.0.0.1:38917``
- ``DMSA_BENCH_EMBEDDING_MODEL``：默认 ``Qwen3-Embedding-0.6B``
- ``DMSA_BENCH_EMBEDDING_DIM``：默认 ``1024``
"""

from __future__ import annotations

import os
import time
from collections.abc import Iterator, Sequence

import requests

DEFAULT_BASE_URL = "http://127.0.0.1:38917"
DEFAULT_MODEL = "Qwen3-Embedding-0.6B"
DEFAULT_DIM = 1024
OLLAMA_BASE_URL = "http://127.0.0.1:11434"
OLLAMA_MODEL = "nomic-embed-text"
OLLAMA_DIM = 768
MAX_BATCH = 8
MAX_BATCH_CHARS = 12000
TIMEOUT = 180
RETRIES = 3


def make_embedder(
    kind: str,
    *,
    base_url: str | None = None,
    model: str | None = None,
    dimension: int | None = None,
    session: requests.Session | None = None,
) -> TeiEmbedder | None:
    """按名字构造嵌入器。

    ``tei`` 走 CPU 容器（Qwen3-Embedding-0.6B，1024 维）；``ollama`` 走
    Ollama 的 GPU 嵌入（默认 nomic-embed-text，768 维），两者维度不同，
    因此指纹与内存库都不可混用。
    """
    if kind == "none":
        return None
    if kind == "ollama":
        return TeiEmbedder(
            base_url=base_url or OLLAMA_BASE_URL,
            model=model or OLLAMA_MODEL,
            dimension=dimension or OLLAMA_DIM,
            session=session,
        )
    if kind == "tei":
        return TeiEmbedder(
            base_url=base_url, model=model, dimension=dimension, session=session
        )
    raise ValueError(f"unknown embedder kind: {kind}")


class TeiEmbedder:
    """TEI 批量嵌入器，带分批、校验与有限重试."""

    dimension: int

    def __init__(
        self,
        base_url: str | None = None,
        model: str | None = None,
        dimension: int | None = None,
        *,
        session: requests.Session | None = None,
    ) -> None:
        """读取端点配置并绑定会话."""
        self.base_url = (
            base_url or os.environ.get("DMSA_BENCH_EMBEDDING_BASE_URL") or DEFAULT_BASE_URL
        ).rstrip("/")
        self.model = model or os.environ.get("DMSA_BENCH_EMBEDDING_MODEL") or DEFAULT_MODEL
        self.dimension = int(
            dimension or os.environ.get("DMSA_BENCH_EMBEDDING_DIM") or DEFAULT_DIM
        )
        self.fingerprint = f"tei:{self.model}:{self.dimension}"
        self._session = session or requests.Session()
        self.calls = 0
        self.texts = 0

    def embed_query(self, text: str) -> list[float]:
        """单条查询向量（检索侧会优先走这个方法）."""
        return self.embed_batch([text])[0]

    def embed_batch(self, texts: Sequence[str]) -> list[list[float]]:
        """返回与输入一一对应的向量."""
        items = [str(text) for text in texts]
        if not items:
            return []
        vectors: list[list[float]] = []
        for batch in self._batches(items):
            vectors.extend(self._request(batch))
        if len(vectors) != len(items):
            raise RuntimeError("embedder returned wrong vector count")
        return vectors

    def _batches(self, items: list[str]) -> Iterator[list[str]]:
        """按条数与字符预算切批."""
        batch: list[str] = []
        budget = 0
        for item in items:
            if batch and (len(batch) >= MAX_BATCH or budget + len(item) > MAX_BATCH_CHARS):
                yield batch
                batch, budget = [], 0
            batch.append(item)
            budget += len(item)
        if batch:
            yield batch

    def _request(self, batch: list[str]) -> list[list[float]]:
        """调用一次 /v1/embeddings 并校验维度."""
        payload = {"model": self.model, "input": batch}
        url = f"{self.base_url}/v1/embeddings"
        last_error: Exception | None = None
        for attempt in range(RETRIES):
            try:
                response = self._session.post(url, json=payload, timeout=TIMEOUT)
                response.raise_for_status()
                self.calls += 1
                self.texts += len(batch)
                data = response.json().get("data") or []
                ordered = sorted(data, key=lambda item: int(item.get("index", 0)))
                vectors = [[float(value) for value in item["embedding"]] for item in ordered]
                if len(vectors) != len(batch):
                    raise RuntimeError("embedding response count mismatch")
                for vector in vectors:
                    if len(vector) != self.dimension:
                        raise RuntimeError(
                            f"embedding dimension mismatch: {len(vector)} != {self.dimension}"
                        )
                return vectors
            except Exception as exc:
                last_error = exc
                time.sleep(2**attempt)
        raise RuntimeError(f"embedding request failed after {RETRIES} attempts: {last_error}")
