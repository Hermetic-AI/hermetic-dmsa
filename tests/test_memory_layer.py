"""L1 MemoryLayer 基础、写入与血缘查询测试。"""

from __future__ import annotations

import pytest

from dmsa.errors import (
    InvalidPromptContextError,
    LineageNotFoundError,
    MissingParentError,
)
from dmsa.memory import (
    LineageDirection,
    LineageQuery,
    MemoryLayer,
    create_prompt_context,
)

# ============================================================================
# 基础
# ============================================================================


def test_memory_layer_creates_empty() -> None:
    """空 MemoryLayer 创建后长度为 0。"""
    layer = MemoryLayer()
    assert len(layer) == 0
    assert "nonexistent" not in layer


def test_create_prompt_context_basic() -> None:
    """create_prompt_context 填充必填字段。"""
    ctx = create_prompt_context(
        system_prompt="you are a helper",
        user_prompt="hello",
        model_name="test-model",
        temperature=0.7,
    )
    assert ctx.system_prompt == "you are a helper"
    assert ctx.user_prompt == "hello"
    assert ctx.model_name == "test-model"
    assert ctx.temperature == 0.7
    assert ctx.prompt_id != ""  # 自动生成
    assert ctx.agent_id != ""  # 自动生成
    assert ctx.request_timestamp > 0


def test_create_prompt_context_requires_some_text() -> None:
    """system_prompt 和 user_prompt 都为空时抛错。"""
    with pytest.raises(InvalidPromptContextError, match="must be non-empty"):
        create_prompt_context()


def test_create_prompt_context_validates_temperature() -> None:
    """温度必须在 [0, 2]。"""
    with pytest.raises(InvalidPromptContextError, match=r"temperature must be in \[0, 2\]"):
        create_prompt_context(system_prompt="x", temperature=3.0)


# ============================================================================
# add_memory
# ============================================================================


def test_add_memory_basic() -> None:
    """add_memory 写入一条记忆并返回 node。"""
    layer = MemoryLayer()
    ctx = create_prompt_context(system_prompt="you are a test agent")
    node = layer.add_memory(content="hello world", prompt_context=ctx)
    assert node.id != ""
    assert node.content == "hello world"
    assert node.creator_prompt_id == ctx.prompt_id
    assert node.creator_agent_id == ctx.agent_id
    assert len(layer) == 1


def test_add_memory_with_parents() -> None:
    """add_memory 支持 parents。"""
    layer = MemoryLayer()
    ctx1 = create_prompt_context(system_prompt="a")
    parent = layer.add_memory(content="parent", prompt_context=ctx1)

    ctx2 = create_prompt_context(system_prompt="b")
    child = layer.add_memory(
        content="child",
        prompt_context=ctx2,
        parents=[parent.id],
    )
    ancestors = layer.get_ancestors(child.id)
    assert any(n.id == parent.id for n in ancestors)


def test_add_memory_with_missing_parent_raises() -> None:
    """parent 不存在时抛 :class:`MissingParentError`。"""
    layer = MemoryLayer()
    ctx = create_prompt_context(system_prompt="x")
    with pytest.raises(MissingParentError):
        layer.add_memory(content="orphan", prompt_context=ctx, parents=["nonexistent"])


def test_add_memory_with_tags_and_importance() -> None:
    """tags / importance 正确传递。"""
    layer = MemoryLayer()
    ctx = create_prompt_context(system_prompt="x")
    node = layer.add_memory(
        content="important note",
        prompt_context=ctx,
        tags=["user_pref", "important"],
        importance=0.9,
        requires_grad=True,
        grad_learning_rate=0.1,
    )
    assert "user_pref" in node.tags
    assert "important" in node.tags
    assert node.importance == 0.9
    assert node.requires_grad is True
    assert abs(node.grad_learning_rate - 0.1) < 1e-6


# ============================================================================
# 查询
# ============================================================================


def test_get_node_existing() -> None:
    """get_node 返回已存在的节点。"""
    layer = MemoryLayer()
    ctx = create_prompt_context(system_prompt="x")
    node = layer.add_memory(content="hello", prompt_context=ctx)
    retrieved = layer.get_node(node.id)
    assert retrieved.id == node.id
    assert retrieved.content == "hello"


def test_get_node_nonexistent_raises() -> None:
    """get_node 找不到时抛 :class:`LineageNotFoundError`。"""
    layer = MemoryLayer()
    with pytest.raises(LineageNotFoundError):
        layer.get_node("nonexistent")


def test_get_ancestors_chain() -> None:
    """3 层链：grandparent -> parent -> child。"""
    layer = MemoryLayer()
    ctx_gp = create_prompt_context(system_prompt="gp")
    gp = layer.add_memory(content="grandparent", prompt_context=ctx_gp)
    ctx_p = create_prompt_context(system_prompt="p")
    p = layer.add_memory(content="parent", prompt_context=ctx_p, parents=[gp.id])
    ctx_c = create_prompt_context(system_prompt="c")
    c = layer.add_memory(content="child", prompt_context=ctx_c, parents=[p.id])

    ancestors = layer.get_ancestors(c.id)
    ancestor_ids = {n.id for n in ancestors}
    assert p.id in ancestor_ids
    assert gp.id in ancestor_ids


def test_query_lineage_with_filters() -> None:
    """query_lineage 支持 importance / tags 过滤。"""
    layer = MemoryLayer()
    ctx = create_prompt_context(system_prompt="x")
    n1 = layer.add_memory(
        content="high importance",
        prompt_context=ctx,
        importance=0.9,
        tags=["important"],
    )
    n2 = layer.add_memory(
        content="low importance",
        prompt_context=ctx,
        importance=0.1,
        tags=["unimportant"],
    )
    # parent 为 n1
    n3 = layer.add_memory(
        content="derived",
        prompt_context=ctx,
        parents=[n1.id],
    )

    query = LineageQuery(
        root_id=n3.id,
        depth=2,
        direction=LineageDirection.UP,
        filters={"min_importance": 0.5, "tags": ["important"]},
    )
    results = layer.query_lineage(query)
    result_ids = {n.id for n in results}
    assert n1.id in result_ids
    assert n2.id not in result_ids


def test_get_creator_returns_prompt_context() -> None:
    """get_creator 找回原始 prompt context。"""
    layer = MemoryLayer()
    ctx = create_prompt_context(
        system_prompt="you are X",
        user_prompt="hello",
        model_name="gpt-test",
    )
    node = layer.add_memory(content="hi", prompt_context=ctx)
    creator = layer.get_creator(node.id)
    assert creator is not None
    assert creator.prompt_id == ctx.prompt_id
    assert creator.system_prompt == "you are X"
