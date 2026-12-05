"""L3 Tool-Use BP 的调用批判器与引擎测试。"""

from __future__ import annotations

from dmsa.toolbp import (
    ToolBPEngine,
    ToolCallCritic,
    make_call_record,
    make_schema_node,
)
from dmsa.types import FeedbackSignal

# ============================================================================
# ToolCallCritic
# ============================================================================


def test_critic_on_success() -> None:
    """成功调用产生低 severity 反馈。"""
    critic = ToolCallCritic()
    record = make_call_record(
        call_id="c1",
        tool_name="get_weather",
        args={"city": "Beijing"},
        result={"temp": 25},
    )
    signal = critic.critique(record)
    assert signal.severity == 0.1
    assert "succeeded" in signal.feedback_text


def test_critic_on_format_error() -> None:
    """format 错误产生 schema 类别反馈。"""
    critic = ToolCallCritic()
    record = make_call_record(
        call_id="c1",
        tool_name="get_date",
        args={"format": "wrong"},
        error="format must be YYYY-MM-DD",
    )
    signal = critic.critique(record)
    assert signal.severity > 0.5
    assert signal.extra_context["category"] == "schema"
    assert "schema" in signal.feedback_text.lower() or "description" in signal.feedback_text.lower()


def test_critic_on_permission_error() -> None:
    """permission 错误。"""
    critic = ToolCallCritic()
    record = make_call_record(
        call_id="c1",
        tool_name="admin_action",
        args={},
        error="unauthorized: missing token",
    )
    signal = critic.critique(record)
    assert signal.extra_context["category"] == "permission"


def test_critic_on_missing_error() -> None:
    """missing 错误。"""
    critic = ToolCallCritic()
    record = make_call_record(
        call_id="c1",
        tool_name="get_user",
        args={"id": 999},
        error="user not found",
    )
    signal = critic.critique(record)
    assert signal.extra_context["category"] == "missing"


def test_critic_on_general_error() -> None:
    """其他错误归为 general。"""
    critic = ToolCallCritic()
    record = make_call_record(
        call_id="c1",
        tool_name="x",
        args={},
        error="something weird happened",
    )
    signal = critic.critique(record)
    assert signal.extra_context["category"] == "general"


def test_critic_batch() -> None:
    """critique_batch 批量。"""
    critic = ToolCallCritic()
    records = [
        make_call_record(call_id="1", tool_name="a", args={}, result="ok"),
        make_call_record(call_id="2", tool_name="b", args={}, error="bad format"),
    ]
    signals = critic.critique_batch(records)
    assert len(signals) == 2
    assert signals[0].severity == 0.1
    assert signals[1].severity > 0.5


# ============================================================================
# ToolBPEngine
# ============================================================================


def test_engine_no_applicable_ops_returns_unchanged() -> None:
    """feedback 不匹配任何启发式时返回原 schema（version 不变）。"""
    engine = ToolBPEngine()
    schema = make_schema_node(
        schema_id="s1",
        name="get_date",
        schema_dict={
            "type": "object",
            "properties": {"format": {"type": "string"}},
        },
    )
    feedback = FeedbackSignal(
        feedback_id="f1",
        target_node_id="get_date",
        feedback_text="this is a random comment with no specific keywords",
        severity=0.5,
        source="USER",
    )
    result = engine.project(schema=schema, feedback=feedback)
    assert result.version == schema.version
    assert result.schema_dict == schema.schema_dict


def test_engine_format_error_updates_description() -> None:
    """format 错误 → UpdateLeafOp 改 description。"""
    engine = ToolBPEngine()
    schema = make_schema_node(
        schema_id="s1",
        name="get_date",
        schema_dict={
            "type": "object",
            "properties": {
                "format": {"type": "string", "description": "a date string"},
            },
        },
    )
    record = make_call_record(
        call_id="c1",
        tool_name="get_date",
        args={"format": "wrong"},
        error="format must be YYYY-MM-DD",
    )
    signal = ToolCallCritic().critique(record)
    new_schema = engine.project(schema=schema, feedback=signal)
    assert new_schema.version == 2
    # description 应被增强
    new_props = new_schema.schema_dict["properties"]
    assert "format" in new_props
    assert new_props["format"]["description"] != "a date string"


def test_engine_required_error_toggles_required() -> None:
    """required 错误 → UpdateRequiredOp。"""
    engine = ToolBPEngine()
    schema = make_schema_node(
        schema_id="s1",
        name="get_user",
        schema_dict={
            "type": "object",
            "properties": {"user_id": {"type": "string", "description": "id"}},
        },
    )
    feedback = FeedbackSignal(
        feedback_id="f1",
        target_node_id="get_user",
        feedback_text="user_id field is required but missing field detected",
        severity=0.9,
        source="USER",
    )
    new_schema = engine.project(schema=schema, feedback=feedback)
    assert new_schema.version == 2
    assert "user_id" in new_schema.schema_dict["required"]


def test_engine_increments_version() -> None:
    """每次 project version+1。"""
    engine = ToolBPEngine()
    schema = make_schema_node(
        schema_id="s1",
        name="x",
        schema_dict={"type": "object", "properties": {"a": {"type": "string"}}},
    )
    feedback = FeedbackSignal(
        feedback_id="f1",
        target_node_id="x",
        feedback_text="format error detected",
        severity=0.5,
        source="USER",
    )
    n1 = engine.project(schema=schema, feedback=feedback)
    assert n1.version == 2
    n2 = engine.project(schema=n1, feedback=feedback)
    assert n2.version == 3


def test_engine_with_existing_description_uses_heuristic() -> None:
    """已有 description 时 heuristics 推断目标。"""
    engine = ToolBPEngine()
    schema = make_schema_node(
        schema_id="s1",
        name="do_thing",
        schema_dict={
            "type": "object",
            "properties": {
                "alpha": {"type": "string", "description": ""},  # 空 description
                "beta": {"type": "string", "description": "very long detailed description here"},
            },
        },
    )
    feedback = FeedbackSignal(
        feedback_id="f1",
        target_node_id="do_thing",
        feedback_text="format error: type mismatch detected",
        severity=0.5,
        source="USER",
    )
    new_schema = engine.project(schema=schema, feedback=feedback)
    # 应该选 alpha（description 更短 = 更模糊）
    alpha_desc = new_schema.schema_dict["properties"]["alpha"]["description"]
    assert alpha_desc != ""  # 被增强了
