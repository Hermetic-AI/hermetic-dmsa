"""ANN 对照基准的确定性语料: 哈希嵌入器与植入金标切片."""

from __future__ import annotations

import hashlib
import math

from dmsa.errors import DMSAError
from dmsa.memory import CodingMemory, SourceMessage


class HashingEmbedder:
    """确定性词袋哈希嵌入器: 无外部依赖, 同文同向量."""

    name = "dmsa-bench-hash-v1"
    dimension = 64

    def embed_batch(self, texts: list[str]) -> list[tuple[float, ...]]:
        """按词哈希到 64 维并做 L2 归一化."""
        out: list[tuple[float, ...]] = []
        for text in texts:
            vector = [0.0] * self.dimension
            for token in text.split():
                digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
                slot = int.from_bytes(digest[:4], "big") % self.dimension
                vector[slot] += 1.0 if digest[4] % 2 else -1.0
            norm = math.sqrt(sum(value * value for value in vector)) or 1.0
            out.append(tuple(value / norm for value in vector))
        return out


def planted_text(topic: int) -> str:
    """植入切片: 与对应查询共享主题词, 与噪声词表零交集."""
    return f"命中 主题T{topic} 关键词K{topic} 目标 文档 切片 修订方案 v{topic}"


def query_text(topic: int) -> str:
    """对照查询: 只与同主题植入切片共享主题词."""
    return f"检索 查询 目标 主题T{topic} 关键词K{topic} 索引"


def noise_text(index: int) -> str:
    """噪声切片: 通用词加唯一噪声词, 与查询词表零交集."""
    return f"噪声N{index} 内容 修订 说明 代码 逻辑 变更 测试 版本 记录"


def chunk_id(memory: CodingMemory, scope: str, text: str) -> str:
    """按正文精确匹配定位切片 ID."""
    rows = memory.store.db.execute(
        "SELECT id FROM chunks WHERE user_id=? AND text=?", (scope, text)
    ).fetchall()
    if len(rows) != 1:
        raise DMSAError(f"planted chunk lookup got {len(rows)} rows for {text!r}")
    return str(rows[0][0])


def write_corpus(
    memory: CodingMemory,
    scope: str,
    total: int,
    topics: int,
) -> dict[int, tuple[str, ...]]:
    """写入 total 条切片(每主题 2 条植入 + 噪声补齐), 返回主题到金标 ID."""
    if total < topics * 2:
        raise DMSAError("corpus size must fit planted slices")
    gold: dict[int, tuple[str, ...]] = {}
    written = 0
    for topic in range(topics):
        texts = [planted_text(topic + 1)]
        memory.add(
            f"planted-{scope}-{topic}",
            scope,
            f"sess-{scope}-{topic}",
            [SourceMessage("assistant", texts[0])],
        )
        texts.append(f"{planted_text(topic + 1)} 补充 边界 情况 {topic + 1}")
        memory.add(
            f"planted2-{scope}-{topic}",
            scope,
            f"sess-{scope}-{topic}",
            [SourceMessage("assistant", texts[1])],
        )
        gold[topic + 1] = tuple(chunk_id(memory, scope, text) for text in texts)
        written += 2
    batch = 500
    call = 0
    while written < total:
        size = min(batch, total - written)
        memory.add(
            f"noise-{scope}-{call}",
            scope,
            f"sess-{scope}-noise-{call}",
            [SourceMessage("assistant", noise_text(written + offset)) for offset in range(size)],
        )
        written += size
        call += 1
    return gold
