"""记录长期、临时、别名和更正事实在 HTTP 时序查询中的表现。"""

import argparse
import json
import tempfile
from pathlib import Path

from fastapi.testclient import TestClient

from benchmarks.coding.source_read_trials import write
from dmsa.mcp_server.http.app import create_app
from dmsa.memory import CodingMemory

TURNS = (
    "Alice lives in Paris from 2020-01-01.",
    "Alice prefers tea from 2020-01-01.",
    "Alice temporarily lives in Berlin from 2024-03-04 until 2024-03-11.",
    "Alice is also known as Ally.",
    "Alice moved to Rome from 2024-06-01.",
)
CASES = (
    ("long_term", "Where does Alice live?", "2024-02-01", "Paris"),
    ("temporary", "Where does Alice live?", "2024-03-06", "Berlin"),
    ("after_temporary", "Where does Alice live?", "2024-04-01", "Paris"),
    ("correction", "Where does Alice live?", "2024-07-01", "Rome"),
    ("alias", "Where does Ally live?", "2024-07-01", "Rome"),
    ("preference", "What does Alice prefer?", "2024-07-01", "tea"),
)


def run(output: Path) -> None:
    """固定输入并逐题保存原始搜索结果和来源。"""
    with tempfile.TemporaryDirectory() as tmp:
        memory = CodingMemory(Path(tmp) / "memory.db")
        try:
            with TestClient(create_app(memory, "key"), headers={"X-Api-Key": "key"}) as client:
                for i, content in enumerate(TURNS):
                    response = client.post(
                        "/add",
                        json={
                            "user_id": "u",
                            "repo": "temporal",
                            "session_id": "s",
                            "request_id": str(i),
                            "messages": [{"role": "user", "content": content}],
                        },
                    )
                    response.raise_for_status()
                rows = []
                for name, query, date, expected in CASES:
                    response = client.post(
                        "/search",
                        json={
                            "user_id": "u",
                            "repo": "temporal",
                            "query": query,
                            "valid_at": date,
                            "top_k": 5,
                            "options": [expected],
                        },
                    )
                    response.raise_for_status()
                    hits = response.json()["data"]
                    content = str(hits[0]["content"]) if hits else ""
                    rows.append(
                        {
                            "name": name,
                            "query": query,
                            "valid_at": date,
                            "expected": expected,
                            "found": expected.casefold() in content.casefold(),
                            "source_visible": "[source=" in content,
                            "response_bytes": len(json.dumps(hits).encode("utf8")),
                            "hits": hits,
                        }
                    )
        finally:
            memory.close()
    write(output, {"turns": TURNS, "rows": rows})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    run(parser.parse_args().output)
