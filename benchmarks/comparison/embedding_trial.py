"""仅在实验中使用动态批次、任务指令和独立指纹。"""

import hashlib
import json
import math
import re
import sys
from collections.abc import Sequence
from time import perf_counter

from benchmarks.comparison.dev_cases import corpus
from benchmarks.comparison.embedding import INSTRUCT, TOKENIZER, WEIGHTS, LocalEmbedding, _onnx
from dmsa.errors import ConsoleError

_TASKS = (
    (
        r"编号|号是|[A-Za-z]+-\d+|\.py",
        "Find original records with the exact requested identifier or path.",
    ),
    (
        r"现在|原来|以前|目前",
        "Find evidence for the person's preference at the requested time and in the same context.",
    ),
)


def batch_vectors(inputs: Sequence[str]) -> list[list[float]]:
    """长度排序后右补齐，每行取最后一个非填充位置，输出还原原序。"""
    import numpy as np

    tok, session = _onnx()
    specs = session.get_inputs()
    if (
        [s.name for s in specs[:3]] != ["input_ids", "attention_mask", "position_ids"]
        or any(isinstance(s.shape[0], int) for s in specs)
        or any(s.shape[1::2] != [8, 128] for s in specs[3:])
    ):
        raise ConsoleError("当前模型不支持实验批次")
    encoded = [tok.encode(t).ids for t in inputs]
    if any(not 0 < len(row) <= 4096 for row in encoded):
        raise ConsoleError("无效的编码长度")
    order = sorted(range(len(inputs)), key=lambda i: len(encoded[i]))
    result: list[list[float]] = [[] for _ in inputs]
    while order:
        n = 1
        while n < min(16, len(order)) and (n + 1) * len(encoded[order[n]]) <= 4096:
            n += 1
        indices, order = order[:n], order[n:]
        width = len(encoded[indices[-1]])
        ids = np.zeros((n, width), dtype=np.int64)
        mask = np.zeros_like(ids)
        for i, index in enumerate(indices):
            length = len(encoded[index])
            ids[i, :length] = encoded[index]
            mask[i, :length] = 1
        args = {
            "input_ids": ids,
            "attention_mask": mask,
            "position_ids": np.maximum(mask.cumsum(axis=1) - 1, 0),
        }
        for s in specs[3:]:
            args[s.name] = np.empty((n, 8, 0, 128), dtype=np.float32)
        hidden = session.run(["last_hidden_state"], args)[0]
        for i, index in enumerate(indices):
            vector = hidden[i, len(encoded[index]) - 1].astype(float)
            norm = float(np.linalg.norm(vector))
            if vector.shape != (1024,) or not math.isfinite(norm) or norm == 0:
                raise ConsoleError("无效的批次向量")
            result[index] = list(vector / norm)
    return result


class ExperimentalEmbedding(LocalEmbedding):
    """实验指纹隔离文本版本、池化、任务模板和执行方式。"""

    def __init__(self, *, tasks: bool = False) -> None:
        """仅使用已校验的本机权重。"""
        super().__init__("qwen3-onnx", 30)
        self.tasks = tasks
        identity = (
            self.fingerprint,
            WEIGHTS,
            TOKENIZER,
            self.dimension,
            INSTRUCT,
            _TASKS if tasks else (),
            "raw-v1",
            "last-unmasked-l2",
            "single",
        )
        self.fingerprint = hashlib.sha256(repr(identity).encode()).hexdigest()

    def embed_query(self, text: str) -> list[float]:
        """按查询内容选择指令，不参考评测标签。"""
        if self.tasks:
            for pattern, instruction in _TASKS:
                if re.search(pattern, text):
                    row = self._vectors([f"Instruct: {instruction}\nQuery: {text}"])[0]
                    self.queries += 1
                    return row
        return super().embed_query(text)


if __name__ == "__main__":
    import numpy as np

    docs = [doc for i in range(3) for doc in corpus(i)[0]]
    model = ExperimentalEmbedding()
    _onnx()
    start = perf_counter()
    baseline = np.asarray(model.embed_batch(docs))
    split = perf_counter()
    batch = np.asarray(batch_vectors(docs))
    stop = perf_counter()
    similarities = (baseline * batch).sum(axis=1)
    sys.stdout.write(
        json.dumps(
            {
                "docs": len(docs),
                "single_s": split - start,
                "batch_s": stop - split,
                "min_cosine": float(np.min(similarities)),
                "mean_cosine": float(similarities.mean()),
            }
        )
        + "\n"
    )
