"""L4 MCP server 的 tools/call 基础工具测试（写入、血缘、反馈、工具记录、快照、检索）。"""

from __future__ import annotations

import pytest

from dmsa.mcp_server import MCPServer
from dmsa.mcp_server.protocol import JsonRpcErrorCode
from dmsa.memory import MemoryLayer
from tests.mcp_server_support import build_server


@pytest.fixture
def server() -> MCPServer:
    """测试用 MCPServer（内存模式）。"""
    return build_server()


def test_dmsa_add_memory_tool(server: MCPServer) -> None:
    """dmsa_add_memory 工具可调用。"""
    response = server.process_request_sync(
        {
            "jsonrpc": "2.0",
            "method": "tools/call",
            "params": {
                "name": "dmsa_add_memory",
                "arguments": {
                    "content": "hello world",
                    "system_prompt": "you are X",
                    "tags": ["test"],
                    "importance": 0.8,
                },
            },
            "id": 10,
        }
    )
    assert "error" not in response, f"got error: {response.get('error')}"
    node = response["result"]["node"]
    assert node["content"] == "hello world"
    assert "test" in node["tags"]
    assert node["importance"] == 0.8


def test_dmsa_add_memory_empty_content_returns_error(server: MCPServer) -> None:
    """空 content 返回 -32001。"""
    response = server.process_request_sync(
        {
            "jsonrpc": "2.0",
            "method": "tools/call",
            "params": {
                "name": "dmsa_add_memory",
                "arguments": {"content": ""},
            },
            "id": 11,
        }
    )
    assert response["error"]["code"] == JsonRpcErrorCode.TOOL_EXECUTION_ERROR.value


def test_dmsa_query_lineage_tool(server: MCPServer) -> None:
    """dmsa_query_lineage 工具可调用。"""
    # 先 add
    r1 = server.process_request_sync(
        {
            "jsonrpc": "2.0",
            "method": "tools/call",
            "params": {
                "name": "dmsa_add_memory",
                "arguments": {"content": "parent", "system_prompt": "p"},
            },
            "id": 20,
        }
    )
    parent_id = r1["result"]["node"]["id"]
    r2 = server.process_request_sync(
        {
            "jsonrpc": "2.0",
            "method": "tools/call",
            "params": {
                "name": "dmsa_add_memory",
                "arguments": {
                    "content": "child",
                    "system_prompt": "c",
                    "parents": [parent_id],
                },
            },
            "id": 21,
        }
    )
    child_id = r2["result"]["node"]["id"]
    # query
    r3 = server.process_request_sync(
        {
            "jsonrpc": "2.0",
            "method": "tools/call",
            "params": {
                "name": "dmsa_query_lineage",
                "arguments": {"node_id": child_id, "depth": 2, "direction": "UP"},
            },
            "id": 22,
        }
    )
    assert r3["result"]["count"] >= 1
    assert any(n["id"] == parent_id for n in r3["result"]["nodes"])


def test_dmsa_feedback_tool(server: MCPServer) -> None:
    """dmsa_feedback 触发 SGA 聚合。"""
    r1 = server.process_request_sync(
        {
            "jsonrpc": "2.0",
            "method": "tools/call",
            "params": {
                "name": "dmsa_add_memory",
                "arguments": {"content": "x", "system_prompt": "s"},
            },
            "id": 30,
        }
    )
    node_id = r1["result"]["node"]["id"]
    r2 = server.process_request_sync(
        {
            "jsonrpc": "2.0",
            "method": "tools/call",
            "params": {
                "name": "dmsa_feedback",
                "arguments": {
                    "target_node_id": node_id,
                    "feedback_text": "this is feedback",
                    "severity": 0.8,
                },
            },
            "id": 31,
        }
    )
    assert r2["result"]["cluster_count"] >= 1


def test_dmsa_tool_call_records_critique(server: MCPServer) -> None:
    """dmsa_tool_call 记录 tool call + 生成 critique。"""
    r = server.process_request_sync(
        {
            "jsonrpc": "2.0",
            "method": "tools/call",
            "params": {
                "name": "dmsa_tool_call",
                "arguments": {
                    "tool_name": "get_date",
                    "args": {"format": "wrong"},
                    "error": "format must be YYYY-MM-DD",
                },
            },
            "id": 40,
        }
    )
    assert r["result"]["record"]["tool_name"] == "get_date"
    assert r["result"]["record"]["has_error"] is True
    assert r["result"]["critique"]["category"] == "schema"


def test_dmsa_snapshot_tool(server: MCPServer) -> None:
    """dmsa_snapshot 打点版本。"""
    # 先 add 一个 node
    server.process_request_sync(
        {
            "jsonrpc": "2.0",
            "method": "tools/call",
            "params": {
                "name": "dmsa_add_memory",
                "arguments": {"content": "x", "system_prompt": "s"},
            },
            "id": 50,
        }
    )
    r = server.process_request_sync(
        {
            "jsonrpc": "2.0",
            "method": "tools/call",
            "params": {
                "name": "dmsa_snapshot",
                "arguments": {"description": "test", "tag": "v0.1"},
            },
            "id": 51,
        }
    )
    assert r["result"]["version_id"]
    assert r["result"]["tag"] == "v0.1"


def test_dmsa_search_tool(server: MCPServer) -> None:
    """dmsa_search 检索（需要 embedder）。"""
    # add 几个 nodes
    for content in ["apple banana", "quantum physics", "apple fruit"]:
        server.process_request_sync(
            {
                "jsonrpc": "2.0",
                "method": "tools/call",
                "params": {
                    "name": "dmsa_add_memory",
                    "arguments": {"content": content, "system_prompt": "s"},
                },
                "id": 60,
            }
        )
    r = server.process_request_sync(
        {
            "jsonrpc": "2.0",
            "method": "tools/call",
            "params": {
                "name": "dmsa_search",
                "arguments": {"query": "apple", "k": 2},
            },
            "id": 61,
        }
    )
    assert r["result"]["count"] >= 1


def test_dmsa_search_works_without_explicit_embedder() -> None:
    """不注入 embedder 构造的 server 也能用 dmsa_search（自动挂 HashEmbedder）。"""
    server = MCPServer(memory_layer=MemoryLayer())
    server.process_request_sync(
        {
            "jsonrpc": "2.0",
            "method": "tools/call",
            "params": {
                "name": "dmsa_add_memory",
                "arguments": {"content": "user prefers dark mode"},
            },
            "id": 76,
        }
    )
    r = server.process_request_sync(
        {
            "jsonrpc": "2.0",
            "method": "tools/call",
            "params": {"name": "dmsa_search", "arguments": {"query": "dark mode"}},
            "id": 77,
        }
    )
    assert "error" not in r, f"got error: {r.get('error')}"
    assert r["result"]["count"] >= 1


def test_unknown_tool_returns_tool_not_found(server: MCPServer) -> None:
    """未知工具返回 -32000。"""
    r = server.process_request_sync(
        {
            "jsonrpc": "2.0",
            "method": "tools/call",
            "params": {"name": "unknown_tool", "arguments": {}},
            "id": 80,
        }
    )
    assert r["error"]["code"] == JsonRpcErrorCode.TOOL_NOT_FOUND.value
