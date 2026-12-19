"""本机专用交叉编码器。只读取校验通过的 ONNX 和 tokenizer，不下载或执行远端代码。"""

import hashlib
from functools import lru_cache
from pathlib import Path
from typing import Any

from dmsa.errors import ConsoleError

# onnx-community/bge-reranker-base-ONNX, f131ae72114cb18333648a2ee6b0942849e8ab95
ROOT = Path.home() / ".dmsa/models/bge-reranker-base-int8"
FILES = {
    "tokenizer.json": "14917dd757b81bc44d4af6b028367351702656670c1954e055dabdfcf21593cf",
    "model_quantized.onnx": "46a1bb4cf46ff1e300d27589d620141fbf04fc0eaf8e7bb6dea5e044475ff387",
}


@lru_cache(maxsize=1)
def _load() -> tuple[Any, Any]:
    import onnxruntime as ort  # type: ignore[import-untyped]
    from tokenizers import Tokenizer

    for name, checksum in FILES.items():
        with (ROOT / name).open("rb") as stream:
            digest = hashlib.sha256()
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(block)
            if digest.hexdigest() != checksum:
                raise ConsoleError("专用精排模型指纹不符")
    tok = Tokenizer.from_file(str(ROOT / "tokenizer.json"))
    tok.enable_truncation(max_length=512)
    tok.enable_padding(pad_id=1, pad_token="<pad>")
    options = ort.SessionOptions()
    options.intra_op_num_threads = 4
    session = ort.InferenceSession(
        str(ROOT / "model_quantized.onnx"), options, providers=["CPUExecutionProvider"]
    )
    return tok, session


def rank(query: str, texts: list[str], stats: dict[str, int]) -> list[int]:
    """按问题和每组原件的联合得分排序，返回严格排列。"""
    import numpy as np

    tok, session = _load()
    batch = tok.encode_batch([(query, t) for t in texts])
    inputs = {
        name: np.asarray([getattr(t, attr) for t in batch], dtype=np.int64)
        for name, attr in (
            ("input_ids", "ids"),
            ("attention_mask", "attention_mask"),
            ("token_type_ids", "type_ids"),
        )
    }
    stats["calls"] += 1
    stats["tokens"] += int(inputs["attention_mask"].sum())
    scores = session.run(None, {i.name: inputs[i.name] for i in session.get_inputs()})[0]
    if scores.shape != (len(texts), 1) or not np.isfinite(scores).all():
        raise ConsoleError("精排得分格式不符")
    return sorted(range(len(texts)), key=lambda i: -float(scores[i, 0]))
