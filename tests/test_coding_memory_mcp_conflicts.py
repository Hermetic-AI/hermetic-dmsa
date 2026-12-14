"""CodingMemory MCP 的写冲突仲裁、合并与跨仓迁移验证。"""

from __future__ import annotations

import json
from pathlib import Path

from dmsa.mcp_server.coding_memory import CodingMemoryMCPServer
from dmsa.memory import CodingMemory, SearchPolicy
from tests.coding_memory_mcp_support import call_tool


def test_coding_memory_mcp_lists_write_conflicts(tmp_path: Path) -> None:
    """跨作者写入后, MCP 能列出待仲裁的写冲突."""
    path = tmp_path / "coding.sqlite"
    memory = CodingMemory(path, policy=SearchPolicy(admission_similarity=0.5, neighbor_window=0))
    server = CodingMemoryMCPServer(memory, "team:alpha", path)
    call_tool(
        server,
        "dmsa_coding_memory_record",
        {
            "request_id": "fix-1",
            "session_id": "session-1",
            "author": "alice",
            "content": "def handler(): return 1  # 用缓存兜底",
        },
    )
    call_tool(
        server,
        "dmsa_coding_memory_record",
        {
            "request_id": "fix-2",
            "session_id": "session-2",
            "author": "bob",
            "content": "def handler(): return 2  # 用缓存兜底",
        },
    )

    listed = call_tool(server, "dmsa_coding_memory_conflicts", {"action": "list"})

    assert '"author": "bob"' in listed["content"][0]["text"]
    assert '"rival_author": "alice"' in listed["content"][0]["text"]
    assert '"status": "open"' in listed["content"][0]["text"]
    memory.close()


def test_coding_memory_mcp_resolves_write_conflict(tmp_path: Path) -> None:
    """仲裁结论经 MCP 回写, 冲突状态变为已解决."""
    path = tmp_path / "coding.sqlite"
    memory = CodingMemory(path, policy=SearchPolicy(admission_similarity=0.5, neighbor_window=0))
    server = CodingMemoryMCPServer(memory, "team:alpha", path)
    call_tool(
        server,
        "dmsa_coding_memory_record",
        {
            "request_id": "fix-1",
            "session_id": "session-1",
            "author": "alice",
            "content": "def handler(): return 1  # 用缓存兜底",
        },
    )
    call_tool(
        server,
        "dmsa_coding_memory_record",
        {
            "request_id": "fix-2",
            "session_id": "session-2",
            "author": "bob",
            "content": "def handler(): return 2  # 用缓存兜底",
        },
    )
    listed = json.loads(call_tool(server, "dmsa_coding_memory_conflicts", {})["content"][0]["text"])

    resolved = call_tool(
        server,
        "dmsa_coding_memory_conflicts",
        {
            "action": "resolve",
            "conflict_id": listed["conflicts"][0]["id"],
            "resolution": "keep_new",
        },
    )

    assert '"applied": true' in resolved["content"][0]["text"]
    assert '"status": "resolved"' in resolved["content"][0]["text"]
    memory.close()


def test_coding_memory_mcp_rejects_invalid_conflict_arguments(tmp_path: Path) -> None:
    """未登记的处置方式与缺失的冲突 ID 都以工具错误返回."""
    path = tmp_path / "coding.sqlite"
    memory = CodingMemory(path)
    server = CodingMemoryMCPServer(memory, "team:alpha", path)

    bad_resolution = call_tool(
        server,
        "dmsa_coding_memory_conflicts",
        {"action": "resolve", "conflict_id": "x", "resolution": "delete_both"},
    )
    missing_id = call_tool(
        server,
        "dmsa_coding_memory_conflicts",
        {"action": "resolve", "resolution": "keep_new"},
    )

    assert bad_resolution["isError"] is True
    assert missing_id["isError"] is True
    memory.close()


def test_coding_memory_mcp_consolidates_and_transfers_experience(tmp_path: Path) -> None:
    """合并与迁移工具回报派生条目与来源, 目标仓库能检索到迁移来的规则."""
    path = tmp_path / "coding.sqlite"
    memory = CodingMemory(path)
    server = CodingMemoryMCPServer(memory, "repo-a", path)
    head = "根因: 缓存失效没有递增 revision。修复: 提交后递增 revision。"
    call_tool(
        server,
        "dmsa_coding_memory_record",
        {
            "request_id": "fix-1",
            "session_id": "session-1",
            "content": head + "改动在 src/cache.py 的 flush_buffer。",
            "repo": "alpha",
        },
    )
    call_tool(
        server,
        "dmsa_coding_memory_record",
        {
            "request_id": "fix-2",
            "session_id": "session-2",
            "content": head + "改动在 src/buffer.py 的 flush_buffer。",
            "repo": "alpha",
        },
    )

    consolidated = call_tool(
        server, "dmsa_coding_memory_consolidate", {"repo": "alpha", "min_group": 2}
    )
    transferred = call_tool(
        server,
        "dmsa_coding_memory_transfer",
        {"source_repo": "alpha", "target_repo": "beta"},
    )
    searched = call_tool(
        server,
        "dmsa_coding_memory_search",
        {"query": "缓存 revision 修复", "repo": "beta"},
    )

    assert '"written"' in consolidated["content"][0]["text"]
    assert '"sources"' in consolidated["content"][0]["text"]
    assert '"transferred"' in transferred["content"][0]["text"]
    assert "缓存" in searched["content"][0]["text"]
    memory.close()


def test_coding_memory_mcp_rejects_invalid_consolidation_arguments(tmp_path: Path) -> None:
    """合并与迁移的越界参数以工具错误返回."""
    path = tmp_path / "coding.sqlite"
    memory = CodingMemory(path)
    server = CodingMemoryMCPServer(memory, "repo-a", path)

    bad_group = call_tool(server, "dmsa_coding_memory_consolidate", {"min_group": 1})
    same_repo = call_tool(
        server,
        "dmsa_coding_memory_transfer",
        {"source_repo": "alpha", "target_repo": "alpha"},
    )
    missing_target = call_tool(server, "dmsa_coding_memory_transfer", {"source_repo": "alpha"})

    assert bad_group["isError"] is True
    assert same_repo["isError"] is True
    assert missing_target["isError"] is True
    memory.close()


def test_coding_memory_mcp_conflicts_include_trust_states(tmp_path: Path) -> None:
    """冲突列表附带双方条目状态, 仲裁方能先看到哪一侧已被反复反驳."""
    path = tmp_path / "coding.sqlite"
    memory = CodingMemory(path, policy=SearchPolicy(admission_similarity=0.5, neighbor_window=0))
    server = CodingMemoryMCPServer(memory, "team:alpha", path)
    call_tool(
        server,
        "dmsa_coding_memory_record",
        {
            "request_id": "fix-1",
            "session_id": "session-1",
            "author": "alice",
            "content": "def handler(): return 1  # 用缓存兜底",
        },
    )
    call_tool(
        server,
        "dmsa_coding_memory_record",
        {
            "request_id": "fix-2",
            "session_id": "session-2",
            "author": "bob",
            "content": "def handler(): return 2  # 用缓存兜底",
        },
    )
    listed = json.loads(
        call_tool(server, "dmsa_coding_memory_conflicts", {"action": "list"})["content"][0]["text"]
    )
    conflict = listed["conflicts"][0]
    # 尚无观测时双方都是中性状态
    assert conflict["states"] == {
        conflict["chunk_id"]: "neutral",
        conflict["rival_chunk_id"]: "neutral",
    }
    for _ in range(2):
        memory.governance.record_verdict(
            "team:alpha", [conflict["chunk_id"]], contradicted=True
        )
    relisted = json.loads(
        call_tool(server, "dmsa_coding_memory_conflicts", {"action": "list"})["content"][0]["text"]
    )
    states = relisted["conflicts"][0]["states"]
    assert states[conflict["chunk_id"]] == "disputed"
    assert states[conflict["rival_chunk_id"]] == "neutral"
    memory.close()
