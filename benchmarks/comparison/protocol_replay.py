"""同一临时库走 HTTP ASGI 与 MCP JSON-RPC，核验真实通道路由。"""

import asyncio
import json
import sys
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from benchmarks.comparison.embedding import LocalEmbedding
from dmsa.errors import ConfigError
from dmsa.mcp_server.coding_memory import CodingMemoryMCPServer
from dmsa.mcp_server.http.app import create_app
from dmsa.mcp_server.protocol import parse_request
from dmsa.memory import CodingMemory, SearchPolicy, capture_search, retrieval_trial


def replay() -> list[dict[str, Any]]:
    """新用户与新措辞走两个接口。匿名统计不保存请求正文。"""
    model = LocalEmbedding("qwen3-onnx", 30)
    policy = SearchPolicy(scope_revision=1, support_state=1, cjk_bigrams=True, max_tokens=1200)
    memory = CodingMemory(":memory:", policy=policy, embedder=model)
    scope = "protocol-user"
    server = CodingMemoryMCPServer(memory, scope, Path(":memory:"))
    rows = []
    docs = [
        "物流单 HF-9137 转运至厦门。",
        "物流单 HF-9131 退回宁波。",
        "我原来早餐喝牛奶。",
        "从今天开始早餐改喝红茶。",
        "飞机选过道座位。",
    ]
    probes = [
        ("帮我追踪物流单 ＨＦ－９１３７", "厦门"),
        ("我现在早餐喝什么", "红茶"),
        ("以前早餐喝哪一种", "牛奶"),
        ("坐飞机怎么选座位", "过道"),
    ]
    try:
        with TestClient(create_app(memory, "local-test")) as client:
            headers = {"Authorization": "Bearer local-test"}
            for i, text in enumerate([*docs, "其他用户私有记录 HF-9137。"]):
                payload = {
                    "request_id": str(i),
                    "user_id": scope if i < len(docs) else "private",
                    "session_id": str(i),
                    "messages": [{"role": "user", "content": text}],
                }
                client.post("/add", headers=headers, json=payload).raise_for_status()
            for enabled in (False, True):
                with retrieval_trial(protect=enabled, grouped=enabled, temporal=enabled):
                    for j, (query, target) in enumerate(probes):
                        for route in ("http", "search", "hybrid_search"):
                            args = {"query": query, "top_k": 5}
                            calls = model.queries
                            with capture_search() as logs:
                                if route == "http":
                                    response = client.post(
                                        "/search", headers=headers, json={**args, "user_id": scope}
                                    )
                                    response.raise_for_status()
                                    hits = response.json()["data"]
                                else:
                                    request = parse_request(
                                        {
                                            "jsonrpc": "2.0",
                                            "id": 1,
                                            "method": "tools/call",
                                            "params": {
                                                "name": "dmsa_coding_memory_" + route,
                                                "arguments": args,
                                            },
                                        }
                                    )
                                    reply = asyncio.run(server.handle(request))
                                    if not reply or reply["result"].get("isError"):
                                        raise ConfigError("MCP 回放失败")
                                    hits = json.loads(reply["result"]["content"][0]["text"])["hits"]
                            if any("其他用户" in h["content"] for h in hits):
                                raise ConfigError("回放发现越权")
                            rows.append(
                                {
                                    "trial": enabled,
                                    "route": route,
                                    "case": j,
                                    "first": bool(hits and target in hits[0]["content"]),
                                    "five": any(target in h["content"] for h in hits),
                                    "vectors": model.queries - calls,
                                    "stages": [e.stage for log in logs for e in log if e.ids],
                                }
                            )
    finally:
        memory.close()
    return rows


if __name__ == "__main__":
    sys.stdout.write(json.dumps(replay()) + "\n")
