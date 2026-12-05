"""L2 聚类后端测试：FallbackSingleLinkBackend 与默认后端。"""

from __future__ import annotations

import pytest

from dmsa.errors import ClusteringFailedError
from dmsa.gradient import FallbackSingleLinkBackend, HashEmbedder
from dmsa.gradient.clustering import get_default_backend
from dmsa.types import GradientSample


def _make_sample_with_embedding(text: str, dim: int = 32) -> GradientSample:
    """造一个带 embedding 的 GradientSample。"""
    embedder = HashEmbedder(dim=dim)
    vec = embedder.embed(text)
    return GradientSample(
        sample_id=text[:8],
        feedback_text=text,
        source="USER",
        severity=1.0,
        embedding=tuple(vec),
    )


def test_fallback_backend_groups_similar_samples() -> None:
    """相同文本（嵌入完全相同）应聚到同一簇。"""
    # 两个完全相同的样本 + 一个 outlier
    samples = [
        _make_sample_with_embedding("apple banana"),
        _make_sample_with_embedding("apple banana"),
        _make_sample_with_embedding("completely different quantum physics"),
    ]
    backend = FallbackSingleLinkBackend(min_cluster_size=2, distance_threshold=0.1)
    clusters = backend.cluster(samples)
    # 2 个 cluster：1 个正常 + 1 个 outlier（包含 quantum physics）
    non_outlier = [c for c in clusters if not c.is_outlier]
    outlier_clusters = [c for c in clusters if c.is_outlier]
    assert len(non_outlier) == 1
    assert len(outlier_clusters) == 1
    assert len(non_outlier[0].support_set) == 2
    assert len(outlier_clusters[0].support_set) == 1


def test_fallback_backend_rejects_unembedded() -> None:
    """未嵌入样本抛 :class:`ClusteringFailedError`。"""
    samples = [
        GradientSample(sample_id="x", feedback_text="a", source="U", severity=1.0, embedding=None)
    ]
    backend = FallbackSingleLinkBackend()
    with pytest.raises(ClusteringFailedError, match="lack embeddings"):
        backend.cluster(samples)


def test_fallback_backend_empty_input() -> None:
    """空输入返回空列表。"""
    backend = FallbackSingleLinkBackend()
    assert backend.cluster([]) == []


def test_fallback_backend_centroid_computed() -> None:
    """质心 = 簇内向量均值。"""
    samples = [
        _make_sample_with_embedding("a", dim=8),
        _make_sample_with_embedding("a", dim=8),  # 完全相同
    ]
    backend = FallbackSingleLinkBackend(min_cluster_size=2, distance_threshold=0.1)
    clusters = backend.cluster(samples)
    assert clusters[0].centroid is not None
    # 质心应等于单个样本的 embedding
    assert clusters[0].centroid == samples[0].embedding


def test_fallback_backend_confidence_is_1_when_perfect() -> None:
    """完全相同的样本簇 confidence ≈ 1.0。"""
    samples = [
        _make_sample_with_embedding("x"),
        _make_sample_with_embedding("x"),
    ]
    backend = FallbackSingleLinkBackend(min_cluster_size=2, distance_threshold=0.1)
    clusters = backend.cluster(samples)
    assert clusters[0].confidence == pytest.approx(1.0)


def test_get_default_backend_returns_fallback() -> None:
    """默认 backend 是 fallback。"""
    backend = get_default_backend()
    assert isinstance(backend, FallbackSingleLinkBackend)
