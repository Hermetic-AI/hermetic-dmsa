"""证据状态相关测试共用的辅助: 临时库、写入、检索、节点定位与 HTTP 入口."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from dmsa.mcp_server.http.app import create_app
from dmsa.memory import CodingMemory, SourceMessage
from dmsa.memory.coding.models import SearchPolicy

# 来源头一侧的方括号说明 (含证据状态闸门加的 [disputed] 等).
HEADER = re.compile(r"^(?:\[[^\[\]]*\]\s*)*")
POLICY = "The employee policy allows business class for senior employees."
TRIP = "I am travelling to Berlin next week."
APPROVAL = "The director approved business class for this trip."
CONCLUSION = "I can book business class for this trip."
CANCELLATION = "The employee policy was cancelled last week."
REINSTATEMENT = "The employee policy was reinstated this morning."
QUERY = "Can I book business class for this trip?"


def memory(path: Path, **switches: int) -> CodingMemory:
    """在临时目录建库; 只打开给定的分项开关, 其余保持关闭."""
    return CodingMemory(path, policy=SearchPolicy(**switches))


def add(mem: CodingMemory, request: str, text: str, user: str = "u", repo: str = "") -> int:
    """以使用者消息写入一段文本, 返回作用域版本."""
    return mem.add(request, user, "s", [SourceMessage("user", text)], repo=repo)


def body(hit: Any) -> str:
    """去掉来源头一侧的方括号说明, 返回交付的正文 (HTTP / MCP 命中是字典, 内部命中是对象)."""
    content = hit["content"] if isinstance(hit, dict) else hit.content
    return HEADER.sub("", str(content)).strip()


def bodies(hits: list[Any]) -> list[str]:
    """返回一批命中的正文."""
    return [body(hit) for hit in hits]


def find(mem: CodingMemory, query: str, user: str = "u", top_k: int = 8, **extra: Any) -> list[str]:
    """走内部检索入口, 返回正文列表."""
    return bodies(mem.search(query, user, top_k, **extra))


def mid_of(mem: CodingMemory, request: str, user: str = "u") -> str:
    """返回某条请求对应消息的 ID."""
    row = mem.store.db.execute(
        "SELECT m.id FROM messages m JOIN requests r ON r.user_id=m.user_id "
        "AND r.request_id=m.request_id WHERE m.user_id=? AND r.request_id=?",
        (user, request),
    ).fetchone()
    return str(row[0])


def node_for(mem: CodingMemory, request: str, line: str, user: str = "u") -> str:
    """返回某条请求里某一行的原文行节点 ID."""
    return f"line\x1f{user}\x1f{mid_of(mem, request, user)}\x1f{line}"


def client(mem: CodingMemory, key: str = "k") -> TestClient:
    """构造走 HTTP 入口的测试客户端."""
    return TestClient(create_app(mem, key), headers={"X-Api-Key": key})


def http_add(http: TestClient, request: str, text: str, user: str = "u", repo: str = "") -> None:
    """经 HTTP 写入一条使用者消息."""
    result = http.post(
        "/add",
        json={
            "request_id": request,
            "user_id": user,
            "session_id": "s",
            "repo": repo,
            "messages": [{"role": "user", "content": text}],
        },
    )
    assert result.is_success, result.text


def http_find(
    http: TestClient, query: str, user: str = "u", top_k: int = 8, **extra: Any
) -> list[str]:
    """经 HTTP 检索, 返回正文列表."""
    result = http.post(
        "/search", json={"query": query, "user_id": user, "top_k": top_k, **extra}
    )
    assert result.is_success, result.text
    return bodies(result.json()["data"])


def state(mem: CodingMemory, node: str, **extra: Any) -> tuple[str, str, int]:
    """返回 (状态, 原因, 完整组数)."""
    verdict = mem.resolve_support("u", [node], **extra)[node]
    return verdict.state.value, verdict.reason, len(verdict.groups)


def scenario(path: Path, **switches: int) -> CodingMemory:
    """订票场景的最小语料: 出差安排、政策条款、特批, 以及一条带两组依据的结论.

    结论「我这次可以订商务舱」在同一行里被两行引用各支撑一次: (政策条款 且 出差安排)
    或 (特批)。两组依据都落在同一个结论节点上, 组间任选一组完整。
    """
    mem = memory(path, **switches)
    add(mem, "trip", TRIP)
    add(mem, "policy", POLICY)
    add(mem, "approval", APPROVAL)
    add(
        mem,
        "cite",
        "\n".join(
            (
                CONCLUSION,
                f"This is because {POLICY[:-1]} and {TRIP[0].lower() + TRIP[1:-1]}.",
                f"This is because {APPROVAL[:-1]}.",
            )
        ),
    )
    return mem
