"""L4 MCP server 测试共用的构造与调用辅助。"""

from __future__ import annotations

from typing import Any

from dmsa.gradient import HashEmbedder
from dmsa.mcp_server import MCPServer
from dmsa.memory import MemoryLayer


def build_server() -> MCPServer:
    """内存模式 MCPServer（注入 HashEmbedder）。"""
    return MCPServer(memory_layer=MemoryLayer(embedder=HashEmbedder(dim=32)))


def add_gradable_node(server: MCPServer, request_id: int = 90) -> str:
    """写入一个 requires_grad=True 的节点，返回 node_id。"""
    r = server.process_request_sync(
        {
            "jsonrpc": "2.0",
            "method": "tools/call",
            "params": {
                "name": "dmsa_add_memory",
                "arguments": {
                    "content": "be concise in answers",
                    "requires_grad": True,
                    "grad_learning_rate": 0.1,
                },
            },
            "id": request_id,
        }
    )
    assert "error" not in r, f"got error: {r.get('error')}"
    return str(r["result"]["node"]["id"])


def send_feedback(server: MCPServer, node_id: str, request_id: int = 91) -> dict[str, Any]:
    """对节点发一条反馈，返回 result dict。"""
    r = server.process_request_sync(
        {
            "jsonrpc": "2.0",
            "method": "tools/call",
            "params": {
                "name": "dmsa_feedback",
                "arguments": {
                    "target_node_id": node_id,
                    "feedback_text": "too verbose, be shorter",
                },
            },
            "id": request_id,
        }
    )
    assert "error" not in r, f"got error: {r.get('error')}"
    return dict(r["result"])
