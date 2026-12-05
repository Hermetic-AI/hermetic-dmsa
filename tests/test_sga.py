"""L2 SGA 融合、冲突检测、条件分支与聚合器端到端测试。"""

from __future__ import annotations

import pytest

from dmsa.errors import FusionConflictError, GradientAggregationError
from dmsa.gradient import (
    ConditionalBranchSynthesizer,
    ConflictDetector,
    RuleBasedFusion,
    SGAAggregator,
    StaticFusion,
    make_sample,
)
from dmsa.gradient.clustering import OUTLIER_CLUSTER_ID
from dmsa.gradient.routing import SynthesizedBranch
from dmsa.types import FusedGradient, GradientSample

# ============================================================================
# StaticFusion
# ============================================================================


def test_static_fusion_basic() -> None:
    """StaticFusion 拼接所有 feedback_text。"""
    samples = [
        GradientSample(sample_id="a", feedback_text="first feedback", source="U", severity=0.5),
        GradientSample(sample_id="b", feedback_text="second feedback", source="U", severity=0.7),
    ]
    fusion = StaticFusion()
    fused = fusion.fuse(cluster_id=0, samples=samples)
    assert "first feedback" in fused.fused_text
    assert "second feedback" in fused.fused_text
    assert fused.support_size == 2
    assert fused.has_conflict is False


def test_static_fusion_empty_raises() -> None:
    """空样本列表抛 :class:`FusionConflictError`。"""
    fusion = StaticFusion()
    with pytest.raises(FusionConflictError):
        fusion.fuse(cluster_id=0, samples=[])


# ============================================================================
# RuleBasedFusion
# ============================================================================


def test_rule_based_detects_conflict_with_negation_and_directive() -> None:
    """簇内既有"不要"又有"必须"时标 has_conflict=True。"""
    samples = [
        GradientSample(sample_id="a", feedback_text="不要使用 markdown", source="U", severity=1.0),
        GradientSample(
            sample_id="b", feedback_text="应该 always use markdown", source="U", severity=1.0
        ),
    ]
    fusion = RuleBasedFusion()
    fused = fusion.fuse(cluster_id=0, samples=samples)
    assert fused.has_conflict is True


def test_rule_based_no_conflict_when_only_directive() -> None:
    """仅有 directive 不标冲突。"""
    samples = [
        GradientSample(sample_id="a", feedback_text="应该详细", source="U", severity=1.0),
        GradientSample(sample_id="b", feedback_text="应该简洁", source="U", severity=1.0),
    ]
    fusion = RuleBasedFusion()
    fused = fusion.fuse(cluster_id=0, samples=samples)
    # "应该简洁" 触发 directive 但没 negation → 没冲突
    assert fused.has_conflict is False


# ============================================================================
# ConflictDetector
# ============================================================================


def _make_fused(cluster_id: int, text: str) -> FusedGradient:
    """构造 FusedGradient。"""
    return FusedGradient(
        cluster_id=cluster_id,
        fused_text=text,
        support_size=1,
        confidence=0.5,
        has_conflict=False,
    )


def test_conflict_detector_finds_distant_clusters() -> None:
    """距离 > 阈值的簇对被标为冲突。"""
    # 两个完全不同的样本
    sa = GradientSample(
        sample_id="a",
        feedback_text="apple",
        source="U",
        severity=1.0,
        embedding=tuple([1.0] + [0.0] * 31),
    )
    sb = GradientSample(
        sample_id="b",
        feedback_text="banana",
        source="U",
        severity=1.0,
        embedding=tuple([-1.0] + [0.0] * 31),
    )
    fused_a = _make_fused(0, "apple text")
    fused_b = _make_fused(1, "banana text")
    detector = ConflictDetector(threshold=0.5)
    conflicts = detector.detect([fused_a, fused_b], {0: [sa], 1: [sb]})
    assert len(conflicts) == 1
    assert conflicts[0][0] == 0
    assert conflicts[0][1] == 1


def test_conflict_detector_threshold_validation() -> None:
    """threshold 必须在 [0, 1]。"""
    with pytest.raises(ValueError, match=r"threshold must be in \[0, 1\]"):
        ConflictDetector(threshold=1.5)


# ============================================================================
# ConditionalBranchSynthesizer
# ============================================================================


def test_branch_synthesizer_creates_branch() -> None:
    """synthesize 返回 SynthesizedBranch。"""
    fa = FusedGradient(
        cluster_id=0, fused_text="use detailed verbose text", support_size=1, confidence=0.5
    )
    fb = FusedGradient(
        cluster_id=1, fused_text="use short concise text", support_size=1, confidence=0.5
    )
    syn = ConditionalBranchSynthesizer()
    branch = syn.synthesize(fa, fb)
    assert isinstance(branch, SynthesizedBranch)
    assert "verbose" in branch.then_text or "concise" in branch.else_text
    # 条件应该提到 verbosity 关键词
    assert branch.condition != "context"  # 检测到了 verbosity


def test_branch_synthesizer_synthesize_all() -> None:
    """synthesize_all 为每个冲突簇生成条件分支。"""
    fa = FusedGradient(cluster_id=0, fused_text="use detailed text", support_size=1, confidence=0.5)
    fb = FusedGradient(cluster_id=1, fused_text="use concise text", support_size=1, confidence=0.5)
    syn = ConditionalBranchSynthesizer()
    branches = syn.synthesize_all(
        conflicts=[(0, 1, 0.8)],
        fused_by_id={0: fa, 1: fb},
    )
    assert 0 in branches
    assert 1 in branches
    assert len(branches[0]) == 1
    assert len(branches[1]) == 1


# ============================================================================
# SGAAggregator 端到端
# ============================================================================


def test_aggregator_empty_samples() -> None:
    """空样本返回空结果。"""
    agg = SGAAggregator()
    result = agg.aggregate([])
    assert result.clusters == ()
    assert result.fused_gradients == ()


def test_aggregator_too_many_samples_raises() -> None:
    """超过 max_samples 抛错。"""
    samples = [
        GradientSample(sample_id=str(i), feedback_text="x", source="U", severity=1.0)
        for i in range(11)
    ]
    agg = SGAAggregator(max_samples=10)
    with pytest.raises(GradientAggregationError):
        agg.aggregate(samples)


def test_aggregator_max_samples_validation() -> None:
    """max_samples <= 0 抛错。"""
    with pytest.raises(ValueError, match="max_samples must be positive"):
        SGAAggregator(max_samples=0)


def test_aggregator_basic_flow() -> None:
    """完整 SGA 流程：embed -> cluster -> fuse。"""
    samples = [
        make_sample(feedback_text="use markdown headers"),
        make_sample(feedback_text="use markdown headers"),
        make_sample(feedback_text="no markdown please"),
        make_sample(feedback_text="no markdown please"),
    ]
    agg = SGAAggregator()
    result = agg.aggregate(samples, feedback_id="fb1")
    # 至少 1 个 cluster + 可能 1 个 outlier
    assert len(result.clusters) >= 1
    assert result.feedback_id == "fb1"


def test_aggregator_embeds_automatically() -> None:
    """make_sample 默认无 embedding；aggregator 自动嵌入。"""
    samples = [make_sample(feedback_text="hello world")]
    agg = SGAAggregator()
    result = agg.aggregate(samples)
    # 至少产生 1 个 fused（outlier 也算）
    assert len(result.fused_gradients) >= 1


def test_aggregator_handles_identical_samples() -> None:
    """全相同样本聚到 1 簇。"""
    samples = [make_sample(feedback_text="same text") for _ in range(5)]
    agg = SGAAggregator()
    result = agg.aggregate(samples)
    non_outlier = [f for f in result.fused_gradients if f.cluster_id != OUTLIER_CLUSTER_ID]
    assert len(non_outlier) == 1
    assert non_outlier[0].support_size == 5


def test_aggregator_conflicting_samples_generate_branches() -> None:
    """冲突样本触发条件分支生成。"""
    samples = [
        make_sample(feedback_text="use verbose detailed text", source="USER", severity=1.0),
        make_sample(feedback_text="use verbose detailed text", source="USER", severity=1.0),
        make_sample(feedback_text="use short concise text", source="USER", severity=1.0),
        make_sample(feedback_text="use short concise text", source="USER", severity=1.0),
    ]
    agg = SGAAggregator(
        fusion=RuleBasedFusion(),  # 显式用 rule-based 检测冲突
    )
    result = agg.aggregate(samples)
    # 至少一个 fused 有 has_conflict=True 或 branch_conditions 非空
    any_conflict = any(
        f.has_conflict or len(f.branch_conditions) > 0 for f in result.fused_gradients
    )
    assert any_conflict
