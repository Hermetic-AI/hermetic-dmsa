"""L4 MCP server 的梯度写回与聚合器注入测试。"""

from __future__ import annotations

import pytest

from dmsa.mcp_server import MCPServer
from dmsa.mcp_server.protocol import JsonRpcErrorCode
from tests.mcp_server_support import add_gradable_node, build_server, send_feedback


@pytest.fixture
def server() -> MCPServer:
    """测试用 MCPServer（内存模式）。"""
    return build_server()


def test_dmsa_apply_gradient_tool(server: MCPServer) -> None:
    """dmsa_apply_gradient 真正把梯度写回 DAG，生成 successor 节点。"""
    node_id = add_gradable_node(server)
    fb = send_feedback(server, node_id)
    cluster_id = fb["fused_gradients"][0]["cluster_id"]
    r = server.process_request_sync(
        {
            "jsonrpc": "2.0",
            "method": "tools/call",
            "params": {
                "name": "dmsa_apply_gradient",
                "arguments": {
                    "feedback_id": fb["feedback_id"],
                    "cluster_id": cluster_id,
                    "target_type": "prompt",
                    "target_id": node_id,
                },
            },
            "id": 70,
        }
    )
    assert "error" not in r, f"got error: {r.get('error')}"
    assert r["result"]["applied"] is True
    assert r["result"]["new_node_id"]
    # successor 的 lineage 可追溯回原节点
    r2 = server.process_request_sync(
        {
            "jsonrpc": "2.0",
            "method": "tools/call",
            "params": {
                "name": "dmsa_query_lineage",
                "arguments": {
                    "node_id": r["result"]["new_node_id"],
                    "direction": "UP",
                },
            },
            "id": 71,
        }
    )
    ancestor_ids = {n["id"] for n in r2["result"]["nodes"]}
    assert node_id in ancestor_ids


def test_dmsa_apply_gradient_unknown_feedback_id(server: MCPServer) -> None:
    """未知 feedback_id 返回工具执行错误。"""
    node_id = add_gradable_node(server)
    r = server.process_request_sync(
        {
            "jsonrpc": "2.0",
            "method": "tools/call",
            "params": {
                "name": "dmsa_apply_gradient",
                "arguments": {
                    "feedback_id": "fb-never-happened",
                    "cluster_id": 0,
                    "target_id": node_id,
                },
            },
            "id": 72,
        }
    )
    assert r["error"]["code"] == JsonRpcErrorCode.TOOL_EXECUTION_ERROR.value


def test_dmsa_apply_gradient_rejects_frozen_node(server: MCPServer) -> None:
    """requires_grad=False 的节点拒绝应用梯度。"""
    r1 = server.process_request_sync(
        {
            "jsonrpc": "2.0",
            "method": "tools/call",
            "params": {
                "name": "dmsa_add_memory",
                "arguments": {"content": "frozen fact"},
            },
            "id": 73,
        }
    )
    node_id = r1["result"]["node"]["id"]
    fb = send_feedback(server, node_id, request_id=74)
    r = server.process_request_sync(
        {
            "jsonrpc": "2.0",
            "method": "tools/call",
            "params": {
                "name": "dmsa_apply_gradient",
                "arguments": {
                    "feedback_id": fb["feedback_id"],
                    "cluster_id": fb["fused_gradients"][0]["cluster_id"],
                    "target_id": node_id,
                },
            },
            "id": 75,
        }
    )
    assert r["error"]["code"] == JsonRpcErrorCode.TOOL_EXECUTION_ERROR.value


def test_set_aggregator_injects_custom_fusion(server: MCPServer) -> None:
    """set_aggregator 注入自定义 aggregator 后，dmsa_feedback 走新后端。"""
    from dmsa.gradient import RuleBasedFusion, SGAAggregator
    from dmsa.mcp_server.handlers import feedback as feedback_module

    original = feedback_module._aggregator
    try:
        feedback_module.set_aggregator(SGAAggregator(fusion=RuleBasedFusion()))
        node_id = add_gradable_node(server, request_id=95)
        r = server.process_request_sync(
            {
                "jsonrpc": "2.0",
                "method": "tools/call",
                "params": {
                    "name": "dmsa_feedback",
                    "arguments": {
                        "target_node_id": node_id,
                        "feedback_text": "should be shorter",
                    },
                },
                "id": 96,
            }
        )
        assert "error" not in r, f"got error: {r.get('error')}"
        # RuleBasedFusion 的输出带 severity 标签，与 StaticFusion 格式不同
        fused_text = r["result"]["fused_gradients"][0]["fused_text"]
        assert "sev=" in fused_text
    finally:
        feedback_module.set_aggregator(original)
