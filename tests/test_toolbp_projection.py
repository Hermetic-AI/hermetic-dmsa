"""L3 Tool-Use BP 的 schema 投影与编辑算子测试。"""

from __future__ import annotations

import pytest

from dmsa.errors import SchemaValidationError
from dmsa.toolbp import UpdateLeafOp, UpdateRequiredOp
from dmsa.toolbp.ast_projection import (
    dump_schema,
    find_node,
    iter_nodes,
    parse_schema,
)
from dmsa.toolbp.edit_ops import apply_edit_op

# ============================================================================
# ast_projection
# ============================================================================


def test_parse_simple_object_schema() -> None:
    """解析最简 object schema。"""
    schema = {
        "type": "object",
        "properties": {
            "name": {"type": "string"},
            "age": {"type": "integer"},
        },
        "required": ["name"],
    }
    root = parse_schema(schema)
    assert root.schema_type == "object"
    assert "name" in root.properties
    assert "age" in root.properties
    assert root.properties["name"].required is True
    assert root.properties["age"].required is False


def test_parse_nested_schema() -> None:
    """解析嵌套 object schema。"""
    schema = {
        "type": "object",
        "properties": {
            "address": {
                "type": "object",
                "properties": {
                    "city": {"type": "string", "description": "city name"},
                },
            },
        },
    }
    root = parse_schema(schema)
    city_node = find_node(root, ("properties", "address", "properties", "city"))
    assert city_node is not None
    assert city_node.description == "city name"


def test_parse_array_schema() -> None:
    """解析 array schema。"""
    schema = {"type": "array", "items": {"type": "string"}}
    root = parse_schema(schema)
    assert root.schema_type == "array"
    assert root.items is not None
    assert root.items.schema_type == "string"


def test_dump_schema_round_trip() -> None:
    """dump_schema 输出与原 schema 等价。"""
    schema = {
        "type": "object",
        "description": "root",
        "properties": {
            "x": {"type": "string", "description": "x field"},
        },
        "required": ["x"],
    }
    root = parse_schema(schema)
    dumped = dump_schema(root)
    assert dumped["type"] == "object"
    assert dumped["description"] == "root"
    assert dumped["required"] == ["x"]
    assert dumped["properties"]["x"]["description"] == "x field"


def test_iter_nodes_visits_all() -> None:
    """iter_nodes 遍历所有节点。"""
    schema = {
        "type": "object",
        "properties": {
            "a": {"type": "string"},
            "b": {"type": "object", "properties": {"c": {"type": "integer"}}},
        },
    }
    root = parse_schema(schema)
    nodes = list(iter_nodes(root))
    # root + a + b + c = 4
    assert len(nodes) == 4


def test_find_node_returns_none_for_missing() -> None:
    """find_node 找不到时返回 None。"""
    root = parse_schema({"type": "object", "properties": {}})
    assert find_node(root, ("properties", "missing")) is None


# ============================================================================
# edit_ops
# ============================================================================


def test_update_leaf_op_changes_description() -> None:
    """UpdateLeafOp 修改 description。"""
    root = parse_schema(
        {
            "type": "object",
            "properties": {"name": {"type": "string", "description": "old"}},
        }
    )
    op = UpdateLeafOp(field_path=("name",), new_description="new desc")
    new_root = apply_edit_op(op, root)
    node = find_node(new_root, ("properties", "name"))
    assert node is not None
    assert node.description == "new desc"


def test_update_leaf_op_keeps_unchanged_fields() -> None:
    """UpdateLeafOp 只修改指定字段，其他不变。"""
    root = parse_schema(
        {
            "type": "object",
            "properties": {"x": {"type": "string", "description": "old"}},
        }
    )
    op = UpdateLeafOp(field_path=("x",), new_description="new")
    new_root = apply_edit_op(op, root)
    node = find_node(new_root, ("properties", "x"))
    assert node is not None
    assert node.schema_type == "string"  # 不变


def test_update_required_op_toggles_required() -> None:
    """UpdateRequiredOp 修改 required 标记。"""
    root = parse_schema(
        {
            "type": "object",
            "properties": {"x": {"type": "string"}},
            "required": [],
        }
    )
    op = UpdateRequiredOp(field_path=("x",), required=True)
    new_root = apply_edit_op(op, root)
    dumped = dump_schema(new_root)
    assert "x" in dumped["required"]


def test_update_required_propagates_to_dump() -> None:
    """UpdateRequiredOp 影响 dump 输出。"""
    root = parse_schema({"type": "object", "properties": {"x": {"type": "string"}}})
    op = UpdateRequiredOp(field_path=("x",), required=True)
    new_root = apply_edit_op(op, root)
    dumped = dump_schema(new_root)
    assert dumped.get("required") == ["x"]


def test_validate_edit_op_rejects_unknown_field() -> None:
    """目标节点不存在抛 :class:`SchemaValidationError`。"""
    root = parse_schema({"type": "object", "properties": {}})
    op = UpdateLeafOp(field_path=("missing",), new_description="x")
    with pytest.raises(SchemaValidationError):
        apply_edit_op(op, root)


def test_validate_edit_op_rejects_invalid_type() -> None:
    """非法 type 抛错。"""
    root = parse_schema({"type": "object", "properties": {"x": {"type": "string"}}})
    op = UpdateLeafOp(field_path=("x",), new_type="not-a-type")
    with pytest.raises(SchemaValidationError):
        apply_edit_op(op, root)


def test_update_required_rejects_non_object() -> None:
    """UpdateRequiredOp 不能用在非 property 节点（items 子节点 / root）。"""
    root = parse_schema(
        {
            "type": "object",
            "properties": {"x": {"type": "string"}},
            "items": {"type": "string"},  # 不合法但用于测错误路径
        }
    )
    # 对 items 节点用 UpdateRequiredOp（path 不是 properties.x 形式）
    op = UpdateRequiredOp(field_path=("items",), required=True)
    with pytest.raises(SchemaValidationError):
        apply_edit_op(op, root)
