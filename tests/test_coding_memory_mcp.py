"""CodingMemory MCP 工具的协议、检索、程序性记忆与错误边界验证。"""

from pathlib import Path
from typing import Any

from dmsa.mcp_server.coding_memory import CodingMemoryMCPServer
from dmsa.memory import CodingMemory
from tests.coding_memory_mcp_support import call_tool


def test_coding_memory_mcp_lists_tools_and_reports_status(tmp_path: Path) -> None:
    """工具发现与状态检查能识别 CodingMemory 后端。"""
    path = tmp_path / "coding.sqlite"
    memory = CodingMemory(path)
    server = CodingMemoryMCPServer(memory, "repo-a", path)

    result = call_tool(server, "dmsa_coding_memory_status", {})

    assert "CodingMemory" in result["content"][0]["text"]
    assert "repo-a" in result["content"][0]["text"]
    memory.close()


def test_coding_memory_mcp_records_then_retrieves_experience(tmp_path: Path) -> None:
    """MCP 写入经验后可在同一 scope 检索到。"""
    path = tmp_path / "coding.sqlite"
    memory = CodingMemory(path)
    server = CodingMemoryMCPServer(memory, "repo-a", path)
    recorded = call_tool(
        server,
        "dmsa_coding_memory_record",
        {
            "request_id": "fix-cache-1",
            "session_id": "session-1",
            "content": (
                "根因: 缓存失效未更新 revision。修复: 提交后递增 revision。"
                "验证: pytest tests/test_cache.py 通过。"
            ),
        },
    )

    searched = call_tool(
        server,
        "dmsa_coding_memory_search",
        {"query": "缓存失效 revision pytest", "top_k": 3},
    )

    assert '"stored": true' in recorded["content"][0]["text"]
    assert "缓存失效" in searched["content"][0]["text"]
    memory.close()


def test_coding_memory_mcp_rejects_invalid_tool_arguments(tmp_path: Path) -> None:
    """参数错误以 MCP 工具错误返回，不会污染记忆库。"""
    path = tmp_path / "coding.sqlite"
    memory = CodingMemory(path)
    server = CodingMemoryMCPServer(memory, "repo-a", path)

    result = call_tool(server, "dmsa_coding_memory_search", {"query": "x", "top_k": True})

    assert result["isError"] is True
    memory.close()


def test_coding_memory_mcp_records_and_matches_procedure(tmp_path: Path) -> None:
    """程序性记忆可经 MCP 沉淀并按触发语境匹配回来。"""
    path = tmp_path / "coding.sqlite"
    memory = CodingMemory(path)
    server = CodingMemoryMCPServer(memory, "repo-a", path)
    recorded = call_tool(
        server,
        "dmsa_coding_memory_procedure",
        {
            "action": "record",
            "request_id": "proc-1",
            "session_id": "session-1",
            "content": (
                "# 修复缓存竞态\n"
                "1. 把版本检查移到锁内\n"
                "2. 提交缓存写入后再发布条目\n"
                "3. 校验读到的版本与期望一致\n"
            ),
        },
    )
    matched = call_tool(
        server,
        "dmsa_coding_memory_procedure",
        {"action": "search", "query": "缓存 竞态 版本检查"},
    )

    assert '"stored": true' in recorded["content"][0]["text"]
    assert "修复缓存竞态" in matched["content"][0]["text"]
    memory.close()


def test_coding_memory_mcp_reports_effectiveness_without_samples(tmp_path: Path) -> None:
    """没有真实样本时有效性报告如实留空, 不伪造数字。"""
    path = tmp_path / "coding.sqlite"
    memory = CodingMemory(path)
    server = CodingMemoryMCPServer(memory, "repo-a", path)

    result = call_tool(server, "dmsa_coding_memory_effectiveness", {})

    assert '"label_recall": null' in result["content"][0]["text"]
    assert '"task_total": 0' in result["content"][0]["text"]
    memory.close()


def test_coding_memory_mcp_returns_recall_explanation(tmp_path: Path) -> None:
    """召回解释工具返回命中通道、命中词项与迭代轮次."""
    path = tmp_path / "coding.sqlite"
    memory = CodingMemory(path)
    server = CodingMemoryMCPServer(memory, "repo-a", path)
    call_tool(
        server,
        "dmsa_coding_memory_record",
        {
            "request_id": "fix-1",
            "session_id": "session-1",
            "content": "根因: 缓存失效没有递增 revision。修复: 提交后递增 revision。",
        },
    )

    result = call_tool(
        server, "dmsa_coding_memory_recall", {"query": "缓存 revision 修复", "hops": 2}
    )

    assert '"channels"' in result["content"][0]["text"]
    assert '"matched_terms"' in result["content"][0]["text"]
    assert '"rounds"' in result["content"][0]["text"]
    assert '"hops": 1' in result["content"][0]["text"]
    memory.close()


def test_coding_memory_mcp_rejects_invalid_recall_arguments(tmp_path: Path) -> None:
    """越界的跳数与 top_k 以工具错误返回."""
    path = tmp_path / "coding.sqlite"
    memory = CodingMemory(path)
    server = CodingMemoryMCPServer(memory, "repo-a", path)

    bad_hops = call_tool(server, "dmsa_coding_memory_recall", {"query": "缓存", "hops": 9})
    bad_top_k = call_tool(server, "dmsa_coding_memory_recall", {"query": "缓存", "top_k": True})

    assert bad_hops["isError"] is True
    assert bad_top_k["isError"] is True
    memory.close()


def test_coding_memory_mcp_hides_internal_exception_details(
    tmp_path: Path, monkeypatch: Any
) -> None:
    """内部异常消息不能将来源内容或本机路径回显给 MCP 客户端。"""
    path = tmp_path / "coding.sqlite"
    memory = CodingMemory(path)
    server = CodingMemoryMCPServer(memory, "repo-a", path)

    def fail_search(*_: Any, **__: Any) -> list[Any]:
        """模拟可能带有敏感值的底层错误。"""
        raise RuntimeError("/private/worktree source=secret-token")

    monkeypatch.setattr(memory, "search", fail_search)
    result = call_tool(server, "dmsa_coding_memory_search", {"query": "cache"})
    message = result["content"][0]["text"]

    assert result["isError"] is True
    assert message == "coding memory operation failed"
    assert "private" not in message
    assert "secret-token" not in message
    memory.close()
