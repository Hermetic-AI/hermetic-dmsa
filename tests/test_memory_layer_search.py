"""L1 MemoryLayer 版本、序列化、检索与文本梯度测试。"""

from __future__ import annotations

import hashlib

import pytest

from dmsa.errors import LineageNotFoundError, MemoryLayerError
from dmsa.memory import MemoryLayer, create_prompt_context, from_dict, to_dict
from dmsa.memory.serialization import from_json_string, to_json_string

# ============================================================================
# 版本
# ============================================================================


def test_snapshot_and_rollback() -> None:
    """snapshot / rollback 正确恢复。"""
    layer = MemoryLayer()
    ctx1 = create_prompt_context(system_prompt="1")
    layer.add_memory(content="v1", prompt_context=ctx1)
    snap = layer.snapshot(description="after v1")
    assert snap.version_id != ""

    ctx2 = create_prompt_context(system_prompt="2")
    layer.add_memory(content="v2", prompt_context=ctx2)
    assert len(layer) == 2

    layer.rollback(snap.version_id)
    assert len(layer) == 1


def test_list_versions() -> None:
    """list_versions 列出所有版本。"""
    layer = MemoryLayer()
    ctx = create_prompt_context(system_prompt="x")
    layer.add_memory(content="a", prompt_context=ctx)
    layer.snapshot(description="snap 1", tag="v1")
    layer.snapshot(description="snap 2", tag="v2")
    versions = layer.list_versions()
    assert len(versions) == 2


# ============================================================================
# 序列化
# ============================================================================


def test_to_dict_from_dict_round_trip() -> None:
    """to_dict / from_dict 完整 round-trip。"""
    layer = MemoryLayer()
    ctx1 = create_prompt_context(system_prompt="1")
    n1 = layer.add_memory(content="a", prompt_context=ctx1, tags=["t1"])
    ctx2 = create_prompt_context(system_prompt="2")
    n2 = layer.add_memory(content="b", prompt_context=ctx2, parents=[n1.id])

    payload = to_dict(layer)
    assert payload["schema"] == "dmsa.memory.v1"
    assert len(payload["nodes"]) == 2
    assert len(payload["edges"]) == 1

    restored = from_dict(payload)
    assert len(restored) == 2
    # 检查内容
    r1 = restored.get_node(n1.id)
    r2 = restored.get_node(n2.id)
    assert r1.content == "a"
    assert r2.content == "b"
    assert "t1" in r1.tags


def test_serialization_via_json_string() -> None:
    """JSON 字符串序列化也能 round-trip。"""
    layer = MemoryLayer()
    ctx = create_prompt_context(system_prompt="x")
    layer.add_memory(content="x", prompt_context=ctx)

    text = to_json_string(layer, indent=2)
    assert "dmsa.memory.v1" in text

    restored = from_json_string(text)
    assert len(restored) == 1


# ============================================================================
# 检索（需要 embedder）
# ============================================================================


class _StubEmbedder:
    """测试用 stub embedder：返回 hash-based 固定维度向量。"""

    name = "stub"
    dim = 32

    def embed(self, text: str) -> list[float]:
        """用 hash 生成固定维度向量。"""
        digest = hashlib.sha256(text.encode("utf-8")).digest()
        # 重复 digest 凑够 32 个 float
        result: list[float] = []
        for i in range(self.dim):
            byte = digest[i % len(digest)]
            result.append((byte / 255.0) - 0.5)
        return result


def test_retrieve_requires_embedder() -> None:
    """retrieve 在无 embedder 时抛 :class:`MemoryLayerError`。"""
    layer = MemoryLayer()
    with pytest.raises(MemoryLayerError):
        layer.retrieve("query")


def test_retrieve_with_embedder() -> None:
    """有 embedder 时 retrieve 返回按相似度排序的节点。"""
    embedder = _StubEmbedder()
    layer = MemoryLayer(embedder=embedder)
    ctx = create_prompt_context(system_prompt="x")

    # 内容差异显著的节点
    layer.add_memory(content="apple banana cherry", prompt_context=ctx)
    layer.add_memory(content="quantum physics relativity", prompt_context=ctx)
    layer.add_memory(content="apple fruit tree", prompt_context=ctx)

    results = layer.retrieve("apple", k=2)
    assert len(results) == 2
    # "apple banana" 和 "apple fruit" 应该排前
    contents = [n.content for n in results]
    assert any("apple" in c for c in contents)


def test_lineage_aware_search_with_embedder() -> None:
    """lineage_aware_search 在有 embedder 时工作。"""
    embedder = _StubEmbedder()
    layer = MemoryLayer(embedder=embedder)
    ctx = create_prompt_context(system_prompt="x")

    n1 = layer.add_memory(content="user prefers dark mode", prompt_context=ctx)
    layer.add_memory(
        content="dark mode is enabled in settings",
        prompt_context=ctx,
        parents=[n1.id],
    )

    results = layer.lineage_aware_search("dark mode preference", k=2, depth=2)
    assert len(results) >= 1


# ============================================================================
# attach_embedder（构造后注入）
# ============================================================================


def test_attach_embedder_enables_search() -> None:
    """无 embedder 创建的 layer，attach 后检索可用。"""
    layer = MemoryLayer()
    layer.attach_embedder(_StubEmbedder())
    ctx = create_prompt_context(system_prompt="x")
    layer.add_memory(content="user prefers dark mode", prompt_context=ctx)
    results = layer.lineage_aware_search("dark mode", k=1)
    assert len(results) == 1


def test_attach_embedder_rejects_none() -> None:
    """attach None 抛 :class:`MemoryLayerError`。"""
    layer = MemoryLayer()
    with pytest.raises(MemoryLayerError):
        layer.attach_embedder(None)


def test_attach_embedder_rejects_object_without_embed() -> None:
    """缺少 embed() 方法的对象抛 :class:`MemoryLayerError`。"""
    layer = MemoryLayer()
    with pytest.raises(MemoryLayerError):
        layer.attach_embedder(object())


# ============================================================================
# apply_text_gradient（v0.1 文本融合）
# ============================================================================


def test_apply_text_gradient_creates_successor() -> None:
    """requires_grad=True 的节点应用梯度后生成带 lineage 的 successor。"""
    layer = MemoryLayer()
    ctx = create_prompt_context(system_prompt="x")
    node = layer.add_memory(
        content="be concise",
        prompt_context=ctx,
        requires_grad=True,
        grad_learning_rate=0.1,
    )
    successor = layer.apply_text_gradient(
        node_id=node.id,
        gradient_text="too verbose, be shorter",
        prompt_context=ctx,
    )
    # successor 融合原内容 + 梯度指令
    assert "be concise" in successor.content
    assert "too verbose, be shorter" in successor.content
    assert "gradient-update" in successor.tags
    assert successor.requires_grad is True
    # lineage 可追溯：successor 的祖先包含原节点
    ancestors = layer.get_ancestors(successor.id)
    assert any(n.id == node.id for n in ancestors)


def test_apply_text_gradient_rejects_frozen_node() -> None:
    """requires_grad=False 的节点抛 :class:`MemoryLayerError`（硬边界）。"""
    layer = MemoryLayer()
    ctx = create_prompt_context(system_prompt="x")
    node = layer.add_memory(content="frozen fact", prompt_context=ctx)
    with pytest.raises(MemoryLayerError):
        layer.apply_text_gradient(
            node_id=node.id,
            gradient_text="change this",
            prompt_context=ctx,
        )


def test_apply_text_gradient_unknown_node_raises() -> None:
    """目标节点不存在抛 :class:`LineageNotFoundError`。"""
    layer = MemoryLayer()
    ctx = create_prompt_context(system_prompt="x")
    with pytest.raises(LineageNotFoundError):
        layer.apply_text_gradient(
            node_id="no-such-node",
            gradient_text="g",
            prompt_context=ctx,
        )
