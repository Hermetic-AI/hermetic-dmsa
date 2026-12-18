"""双系统真实 HTTP、SSE 及断点重试。"""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.console_support import make_client

Json = dict[str, Any]
SECRET = "mock-only-sensitive-value"


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    path = tmp_path / "db"
    path.touch()
    return make_client(path, tmp_path, allow_jobs=True, allow_writes=True, allow_models=True)


@pytest.fixture
def server(monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[str, list[Json]]]:
    calls: list[Json] = []
    data: dict[str, str] = {}
    fail_once = threading.Event()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            token = self.headers.get("Authorization")
            assert token == "Bearer " + SECRET
            calls.append({"path": self.path, **body})
            status = 200
            response: Json = {"echo": token, "nested": {"secret": SECRET}}
            if self.path == "/v1/chat/completions":
                response.update(choices=[{"message": {"content": "1"}}], usage={"total_tokens": 7})
            else:
                ns = body["user"]
                if self.path.endswith("add"):
                    assert isinstance(body["messages"], list)
                    data[ns] = body["messages"][0]["content"]
                elif self.path.endswith("find"):
                    assert isinstance(body["limit"], int)
                    if self.path.startswith("/b") and not fail_once.is_set():
                        fail_once.set()
                        status = 503
                    value = data[ns] if self.path.startswith("/a") else "Sydney"
                    response.update(results=[{"memory": value}])
                else:
                    data.pop(ns, None)
            self.send_response(status)
            self.end_headers()
            self.wfile.write(json.dumps(response).encode())

    http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=http.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{http.server_port}"
    monkeypatch.setenv("MOCK_MEMORY_KEY", SECRET)
    monkeypatch.setenv("OPENAI_API_KEY", SECRET)
    monkeypatch.setenv("OPENAI_BASE_URL", url + "/v1")
    try:
        yield url, calls
    finally:
        http.shutdown()
        http.server_close()
        thread.join()


def cfg(url: str, name: str) -> Json:
    return {
        "name": name,
        "version": "v1",
        "adapter_type": "http_custom",
        "connection": {
            "base_url": url + "/" + name,
            "headers": {"Authorization": "Bearer env:MOCK_MEMORY_KEY"},
            "endpoints": {"ingest": "/add", "search": "/find", "reset": "/clear"},
        },
        "payload_mapping": {
            "ingest_body": {"messages": "{{turns}}", "user": "{{namespace}}"},
            "search_body": {"user": "{{namespace}}", "q": "{{query}}", "limit": "{{params.top_k}}"},
            "reset_body": {"user": "{{namespace}}"},
            "search_response_path": "$.results[*].memory",
        },
        "default_params": {"top_k": 5, "ingest_wait_ms": 10, "concurrency": 2},
    }


def sample(i: int) -> Json:
    return {
        "case_id": str(i),
        "sessions": [[{"role": "user", "content": "Paris"}]],
        "query": "City?",
        "ground_truth": "Paris",
        "category": str(i % 2),
    }


def wait(client: TestClient, path: str) -> Json:
    for _ in range(300):
        result: Json = client.get(path).json()
        if result["status"] not in ("queued", "running"):
            return result
        time.sleep(0.1)
    pytest.fail("comparison worker did not finish")


def test_two_systems(client: TestClient, tmp_path: Path, server: tuple[str, list[Json]]) -> None:
    url, calls = server
    path = tmp_path / "input.json"
    path.write_text(json.dumps([{"nested": sample(i)} for i in range(4)]), encoding="utf8")
    ds = client.post(
        "/api/datasets",
        json={
            "name": "test",
            "source_path": str(path),
            "field_mapping": {k: "$.nested." + k for k in sample(0)},
        },
    ).json()
    root = "/api/datasets/" + ds["id"]
    assert client.get(root + "/preview").json()["items"][0] == sample(0)
    assert client.post(root + "/splits", json={"name": "all", "count": None}).json()["count"] == 4
    path.unlink()
    systems = [client.post("/api/systems", json=cfg(url, n)).json() for n in ("a", "b")]
    a, b = [s["id"] for s in systems]
    assert SECRET not in str(systems)
    probe = client.post(f"/api/systems/{a}/dry-run").json()
    assert probe["ok"]
    assert SECRET not in str(probe)
    assert [step["step"] for step in probe["steps"]] == ["ingest", "search", "reset"]
    assert probe["memories"] == ["My city is Paris."]
    calls.clear()
    response = client.post(
        "/api/experiments",
        json={
            "dataset_id": ds["id"],
            "split_name": "all",
            "system_ids": [a, b],
            "overrides": {a: {"top_k": 3}},
            "evaluator_config": {"judge_model": "mock"},
        },
    )
    exp = response.json()["id"]
    api = "/api/experiments/" + exp
    assert client.patch("/api/systems/" + a, json={"version": "v2"}).is_success
    assert client.delete("/api/systems/" + b).is_success
    assert len(client.get("/api/systems").json()["items"]) == 1
    first = wait(client, api)
    assert first["status"] == "partial_failed"
    assert first["runs"][0]["system_snapshot"]["version"] == "v1"
    assert first["runs"][1]["progress"] == {"total": 4, "completed": 3, "failed": 1}
    assert len([c for c in calls if c["path"].endswith("add")]) == 8
    assert client.post(api + "/retry-failed").is_success
    final = wait(client, api)
    assert final["status"] == "completed"
    assert client.post(api + "/retry-failed").status_code == 400
    inserts = [c["user"] for c in calls if c["path"].endswith("add")]
    assert len(inserts) == 9
    assert set(inserts) == {f"{exp}__{s}__{i}" for s in (a, b) for i in range(4)}
    assert {c["limit"] for c in calls if c["path"] == "/a/find"} == {3}
    assert all("ground_truth" not in c for c in calls)
    report = client.get(api + "/compare").json()
    assert report["official_score"] is None
    assert [r["f1"] for r in report["items"]] == [1, 0]
    assert all(
        r["judge"] == 1 and r["tokens"] == 28 and r["p95_ms"] >= r["p50_ms"]
        for r in report["items"]
    )
    assert len(client.get(api + "/compare?group_by=category").json()["items"]) == 4
    diff = client.get(api + "/cases?diff_only=true&limit=2").json()
    assert diff["total"] == 4
    assert len(diff["items"]) == 2
    assert len(diff["items"][0]["results"]) == 2
    stream = client.get(api + "/stream")
    assert stream.headers["content-type"].startswith("text/event-stream")
    events = [
        json.loads(line[6:]) for line in stream.text.splitlines() if line.startswith("data: ")
    ]
    assert sum(e["type"] == "progress" for e in events) == 9
    cursor = stream.text.split("id: ")[-1].splitlines()[0]
    assert "data:" not in client.get(api + "/stream", headers={"Last-Event-ID": cursor}).text
    assert SECRET not in str([diff, final, events])
    jobs = tmp_path / "benchmarks/results/.console-jobs"
    for run in final["runs"]:
        lines = (jobs / run["log_file_path"]).read_text(encoding="utf8").splitlines()
        assert [json.loads(line) for line in lines] == [
            e for e in events if e["run_id"] == run["id"]
        ]
    assert all(SECRET.encode() not in p.read_bytes() for p in jobs.rglob("*") if p.is_file())
