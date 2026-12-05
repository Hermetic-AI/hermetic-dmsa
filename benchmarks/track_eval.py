"""在本地独立答案器下比较文本时序和图文保真，逐题记分与字节数。"""

from __future__ import annotations

import argparse
import base64
import json
import subprocess
import tempfile
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from dmsa.mcp_server.http.app import create_app
from dmsa.mcp_server.http.contracts import parse_parts
from dmsa.memory import AsOf, CodingMemory, scope_key


def _answer(argv: list[str], query: dict[str, Any], evidence: list[dict[str, Any]]) -> str:
    """答案器只看到题目和证据，参考答案由外层独立比较。"""
    payload = {"query": query["query"], "options": query.get("options", []), "evidence": evidence}
    result = subprocess.run(
        argv,
        input=json.dumps(payload, ensure_ascii=False),
        encoding="utf8",
        capture_output=True,
        check=True,
        timeout=120,
    )
    answer = json.loads(result.stdout)["answer"]
    if not isinstance(answer, str):
        raise ValueError("answer must be text")
    return answer.strip().casefold()


def _full_event(mem: CodingMemory, scope: str, cid: str) -> list[dict[str, Any]]:
    """用同一命中事件的全部原图作保真对照。"""
    rows = mem.store.db.execute(
        "SELECT p.text,p.digest,a.mime,a.bytes FROM media_parts p "
        "LEFT JOIN media_assets a USING(user_id,digest) WHERE p.user_id=? AND p.mid=COALESCE("
        "(SELECT message_id FROM chunks WHERE user_id=? AND id=?),?) ORDER BY p.ordinal",
        (scope, scope, cid, cid),
    )
    return [
        {
            "type": "image_url",
            "image_url": {"url": f"data:{mime};base64," + base64.b64encode(data).decode()},
        }
        if digest
        else {"type": "text", "text": text}
        for text, digest, mime, data in rows
    ]


def _bytes(rows: list[dict[str, Any]]) -> int:
    return sum(
        len(base64.b64decode(part["image_url"]["url"].partition(",")[2]))
        for row in rows
        if isinstance(row["content"], list)
        for part in row["content"]
        if part["type"] == "image_url"
    )


def evaluate(data: dict[str, Any]) -> dict[str, Any]:
    """按事件回放 Add/Search；文本控制使用同版本通用排序，视觉控制固定事件。"""
    runs = []
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    with tempfile.TemporaryDirectory() as tmp:
        mem = CodingMemory(Path(tmp) / "test.db")
        try:
            with TestClient(create_app(mem, "local"), headers={"X-Api-Key": "local"}) as client:
                for event in data["events"]:
                    payload = event["payload"]
                    if event["op"] == "add":
                        client.post("/add", json=payload).raise_for_status()
                        continue
                    if event["op"] != "search" or event["track"] not in ("text", "media"):
                        raise ValueError("invalid evaluation event")
                    started = time.perf_counter()
                    response = client.post("/search", json=payload)
                    response.raise_for_status()
                    evidence = response.json()["data"]
                    ms = (time.perf_counter() - started) * 1000
                    user, repo = payload["user_id"], payload.get("repo", "")
                    if event["track"] == "media":
                        scope = scope_key(user, repo)
                        control = [
                            {**r, "content": _full_event(mem, scope, r["id"]) or r["content"]}
                            for r in evidence
                        ]
                    else:
                        query, _ = parse_parts(payload["query"])
                        k = payload.get("top_k", 5)
                        rev = payload.get("known_at_revision")
                        raw = (
                            mem.search(query, user, k, repo=repo)
                            if rev is None
                            else (
                                mem.search_as_of(query, user, k, AsOf(revision=rev), repo=repo).hits
                            )
                        )
                        control = [
                            {"id": h.id, "content": h.content, "score": h.score} for h in raw
                        ]
                    gold = event["answer"].strip().casefold()
                    row = {
                        "id": event["id"],
                        "slice": event["slice"],
                        "track": event["track"],
                        "control_correct": _answer(data["answer_argv"], payload, control) == gold,
                        "candidate_correct": _answer(data["answer_argv"], payload, evidence)
                        == gold,
                        "control_bytes": _bytes(control),
                        "candidate_bytes": _bytes(evidence),
                        "search_ms": ms,
                    }
                    runs.append(row)
                    groups[f"{event['track']}/{event['slice']}"].append(row)
        finally:
            mem.close()
    return {
        "runs": runs,
        "slices": {
            key: {
                "n": len(rows),
                "accuracy_delta": sum(
                    int(r["candidate_correct"]) - int(r["control_correct"]) for r in rows
                )
                / len(rows),
                "candidate_image_bytes": sum(r["candidate_bytes"] for r in rows),
                "control_image_bytes": sum(r["control_bytes"] for r in rows),
            }
            for key, rows in groups.items()
        },
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    args.output.write_text(
        json.dumps(evaluate(json.loads(args.manifest.read_text(encoding="utf8"))), indent=2),
        encoding="utf8",
    )
