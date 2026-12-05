"""时序 as-of 查询在 CodingMemory MCP 工具上的行为测试."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from dmsa.mcp_server.coding_memory import CodingMemoryMCPServer
from dmsa.mcp_server.protocol import parse_request
from dmsa.memory import CodingMemory, SourceMessage

# 第一条是较早写入的证据, 后一条是同主题但更晚写入的证据.
OLD_EVIDENCE = "缓存失效导致重复加载, 修复方式是提交后递增版本号。"
NEW_EVIDENCE = "缓存失效导致连接重建, 根因是租约没有续期。"


def _call_as_of(server: CodingMemoryMCPServer, arguments: dict[str, Any]) -> dict[str, Any]:
    """调用 MCP 时序检索工具并返回协议结果."""
    request = parse_request(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {
                "name": "dmsa_coding_memory_search_as_of",
                "arguments": arguments,
            },
        }
    )
    return dict(server._call(request)["result"])


def _server(tmp_path: Path) -> tuple[CodingMemory, CodingMemoryMCPServer]:
    """构造写入两条同主题证据的 memory 与 MCP server."""
    path = tmp_path / "coding.sqlite"
    memory = CodingMemory(path)
    memory.add("r1", "u", "s1", [SourceMessage("assistant", OLD_EVIDENCE)])
    memory.add("r2", "u", "s2", [SourceMessage("assistant", NEW_EVIDENCE)])
    return memory, CodingMemoryMCPServer(memory, "u", path)


def test_coding_memory_mcp_search_as_of_reports_revision(tmp_path: Path) -> None:
    """MCP 时序检索工具返回命中与作用域当前写入序号."""
    memory, server = _server(tmp_path)

    result = _call_as_of(server, {"query": "缓存失效", "as_of_revision": 1})
    text = result["content"][0]["text"]

    assert '"scope_revision": 2' in text
    assert '"revision": 1' in text
    assert "连接重建" not in text
    memory.close()


def test_coding_memory_mcp_search_as_of_requires_coordinate(tmp_path: Path) -> None:
    """两种坐标都没给出时以工具错误返回."""
    memory, server = _server(tmp_path)

    result = _call_as_of(server, {"query": "缓存失效"})

    assert result["isError"] is True
    memory.close()


def test_coding_memory_mcp_search_as_of_rejects_invalid_revision(tmp_path: Path) -> None:
    """非法的写入序号以工具错误返回."""
    memory, server = _server(tmp_path)

    result = _call_as_of(server, {"query": "缓存失效", "as_of_revision": -3})

    assert result["isError"] is True
    memory.close()
