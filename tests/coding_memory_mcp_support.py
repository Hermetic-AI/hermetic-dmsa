"""CodingMemory MCP 测试共用的工具调用辅助。"""

from __future__ import annotations

from typing import Any

from dmsa.mcp_server.coding_memory import CodingMemoryMCPServer
from dmsa.mcp_server.protocol import parse_request


def call_tool(
    server: CodingMemoryMCPServer, name: str, arguments: dict[str, Any]
) -> dict[str, Any]:
    """调用一个 MCP 工具并返回协议结果。"""
    request = parse_request(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        }
    )
    response = server._call(request)
    return dict(response["result"])
