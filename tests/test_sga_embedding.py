"""L2 嵌入层测试：HashEmbedder 与余弦工具。"""

from __future__ import annotations

import math

import pytest

from dmsa.gradient import HashEmbedder
from dmsa.gradient.embedding import (
    cosine_distance,
    cosine_similarity,
    normalize_vector,
    vector_mean,
)

# ============================================================================
# HashEmbedder
# ============================================================================


def test_hash_embedder_deterministic() -> None:
    """HashEmbedder 确定性：相同输入相同输出。"""
    embedder = HashEmbedder(dim=64)
    v1 = embedder.embed("hello")
    v2 = embedder.embed("hello")
    assert v1 == v2
    assert len(v1) == 64


def test_hash_embedder_different_for_different_text() -> None:
    """HashEmbedder 对不同输入产生不同输出。"""
    embedder = HashEmbedder(dim=64)
    v1 = embedder.embed("hello")
    v2 = embedder.embed("world")
    assert v1 != v2


def test_hash_embedder_dim_validation() -> None:
    """dim <= 0 抛错。"""
    with pytest.raises(ValueError, match="dim must be positive"):
        HashEmbedder(dim=0)


def test_hash_embedder_batch() -> None:
    """embed_batch 批量处理。"""
    embedder = HashEmbedder(dim=32)
    results = embedder.embed_batch(["a", "b", "c"])
    assert len(results) == 3
    assert all(len(v) == 32 for v in results)


def test_hash_embedder_rejects_non_string() -> None:
    """非 str 输入抛错。"""
    embedder = HashEmbedder()
    with pytest.raises(TypeError):
        embedder.embed(123)  # type: ignore[arg-type]


# ============================================================================
# 余弦工具
# ============================================================================


def test_cosine_similarity_identical() -> None:
    """相同向量余弦相似度 = 1.0。"""
    v = [1.0, 0.0, 0.0]
    assert abs(cosine_similarity(v, v) - 1.0) < 1e-6


def test_cosine_similarity_orthogonal() -> None:
    """正交向量余弦相似度 = 0.0。"""
    a = [1.0, 0.0]
    b = [0.0, 1.0]
    assert abs(cosine_similarity(a, b)) < 1e-6


def test_cosine_distance_invariant() -> None:
    """cosine_distance = 1 - cosine_similarity。"""
    a = [1.0, 2.0, 3.0]
    b = [4.0, 5.0, 6.0]
    sim = cosine_similarity(a, b)
    dist = cosine_distance(a, b)
    assert abs(sim + dist - 1.0) < 1e-6


def test_cosine_dim_mismatch_raises() -> None:
    """维度不匹配抛错。"""
    with pytest.raises(ValueError, match="dimension mismatch"):
        cosine_similarity([1.0], [1.0, 2.0])


def test_normalize_vector() -> None:
    """归一化后模长 = 1。"""
    v = [3.0, 4.0]
    n = normalize_vector(v)
    assert abs(math.sqrt(n[0] ** 2 + n[1] ** 2) - 1.0) < 1e-6


def test_vector_mean() -> None:
    """向量均值正确。"""
    result = vector_mean([[1.0, 0.0], [3.0, 0.0]])
    assert result == [2.0, 0.0]


def test_vector_mean_empty_raises() -> None:
    """空序列抛错。"""
    with pytest.raises(ValueError, match="cannot compute mean of empty sequence"):
        vector_mean([])
