"""L4 MCP server 协议层与 server 级方法测试。"""

from __future__ import annotations

import json

import pytest

from dmsa.errors import InvalidRequestError
from dmsa.mcp_server import MCPServer
from dmsa.mcp_server.protocol import (
    JsonRpcErrorCode,
    parse_request,
)
from dmsa.mcp_server.tools import (
    DMSA_TOOLS,
    TOOL_ADD_MEMORY,
    TOOL_FEEDBACK,
    TOOL_SNAPSHOT,
)
from tests.mcp_server_support import build_server


@pytest.fixture
def server() -> MCPServer:
    """测试用 MCPServer（内存模式）。"""
    return build_server()


# ============================================================================
# protocol 层
# ============================================================================


def test_parse_request_valid() -> None:
    """合法 JSON-RPC 请求解析成功。"""
    payload = json.dumps(
        {
            "jsonrpc": "2.0",
            "method": "tools/list",
            "params": {},
            "id": 1,
        }
    )
    req = parse_request(payload)
    assert req.method == "tools/list"
    assert req.id == 1


def test_parse_request_invalid_json_raises() -> None:
    """非法 JSON 抛 :class:`InvalidRequestError`。"""
    with pytest.raises(InvalidRequestError):
        parse_request("not json")


def test_parse_request_wrong_version_raises() -> None:
    """非 2.0 抛错。"""
    with pytest.raises(InvalidRequestError):
        parse_request({"jsonrpc": "1.0", "method": "x", "params": {}, "id": 1})


def test_parse_request_missing_method_raises() -> None:
    """缺 method 抛错。"""
    with pytest.raises(InvalidRequestError):
        parse_request({"jsonrpc": "2.0", "params": {}, "id": 1})


def test_parse_request_params_must_be_object() -> None:
    """params 必须是 dict。"""
    with pytest.raises(InvalidRequestError):
        parse_request({"jsonrpc": "2.0", "method": "x", "params": [1, 2], "id": 1})


# ============================================================================
# server 端 initialize / tools/list
# ============================================================================


def test_initialize_returns_server_info(server: MCPServer) -> None:
    """initialize 返回 server info + capabilities。"""
    response = server.process_request_sync(
        {"jsonrpc": "2.0", "method": "initialize", "params": {}, "id": 1}
    )
    assert response["jsonrpc"] == "2.0"
    assert response["id"] == 1
    assert response["result"]["serverInfo"]["name"] == "hermetic-dmsa"
    assert "tools" in response["result"]["capabilities"]


def test_tools_list_returns_7_tools(server: MCPServer) -> None:
    """tools/list 返回 7 个工具。"""
    response = server.process_request_sync(
        {"jsonrpc": "2.0", "method": "tools/list", "params": {}, "id": 2}
    )
    assert response["result"]["tools"]
    tool_names = {t["name"] for t in response["result"]["tools"]}
    assert "dmsa_add_memory" in tool_names
    assert "dmsa_query_lineage" in tool_names
    assert "dmsa_feedback" in tool_names
    assert "dmsa_apply_gradient" in tool_names
    assert "dmsa_tool_call" in tool_names
    assert "dmsa_snapshot" in tool_names
    assert "dmsa_search" in tool_names


def test_ping_returns_empty_result(server: MCPServer) -> None:
    """ping 返回空 result。"""
    response = server.process_request_sync(
        {"jsonrpc": "2.0", "method": "ping", "params": {}, "id": 3}
    )
    assert response["result"] == {}


def test_unknown_method_returns_method_not_found(server: MCPServer) -> None:
    """未知 method 返回 -32601。"""
    response = server.process_request_sync(
        {"jsonrpc": "2.0", "method": "unknown_method", "params": {}, "id": 4}
    )
    assert response["error"]["code"] == JsonRpcErrorCode.METHOD_NOT_FOUND.value


# ============================================================================
# 全局 DMSA_TOOLS 注册
# ============================================================================


def test_all_7_tools_registered() -> None:
    """7 个工具全部注册到 DMSA_TOOLS。"""
    expected = {
        TOOL_ADD_MEMORY,
        "dmsa_query_lineage",
        TOOL_FEEDBACK,
        "dmsa_apply_gradient",
        "dmsa_tool_call",
        TOOL_SNAPSHOT,
        "dmsa_search",
    }
    actual = set(DMSA_TOOLS.keys())
    assert expected.issubset(actual), f"missing: {expected - actual}"
