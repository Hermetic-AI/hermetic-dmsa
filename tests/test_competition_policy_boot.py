"""Boot the actual competition CLI against a loopback embedding double, twice and after rollback."""

import json
import os
import socket
import subprocess
import sys
import time
from contextlib import contextmanager
from dataclasses import asdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from urllib.error import URLError
from urllib.request import Request, urlopen

from dmsa.gradient.policy import RetrievalPolicy
from dmsa.gradient.replay_models import digest


class Embeddings(BaseHTTPRequestHandler):
    def do_POST(self):
        payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        texts = payload["input"]
        vectors = [
            {"index": i, "object": "embedding", "embedding": [1.0, 0.0]}
            for i in range(len(texts) if isinstance(texts, list) else 1)
        ]
        data = json.dumps(
            {
                "object": "list",
                "data": vectors,
                "model": "test",
                "usage": {"prompt_tokens": 1, "total_tokens": 1},
            }
        ).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


@contextmanager
def server(path, embeddings, release, candidate=False):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    env = {
        **os.environ,
        "DMSA_MEMORY_API_KEY": "boot-test",
        "DMSA_EMBEDDING_API_KEY": "stub",
        "DMSA_VECTOR_URL": "",
        "DMSA_RSI_ENABLED": "true",
        "DMSA_EMBEDDING_MODEL": "text-embedding-v4",
        "DMSA_FROZEN_POLICY": str(release) if release else "",
        "DMSA_EMBEDDING_BASE_URL": f"http://127.0.0.1:{embeddings.server_port}/v1",
    }
    proc = subprocess.Popen(
        [
            sys.executable,
            "-c",
            "from dmsa.mcp_server.http.cli import main; main()",
            "--profile",
            "competition",
            "--dimension",
            "2",
            "--storage",
            str(path),
            "--port",
            str(port),
            *(["--candidate-chain"] if candidate else []),
        ],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    url = f"http://127.0.0.1:{port}"
    try:
        for _ in range(150):
            if proc.poll() is not None:
                raise RuntimeError(proc.stderr.read().decode(errors="replace")[-1200:])
            try:
                with urlopen(url + "/health", timeout=0.4):
                    break
            except (OSError, URLError):
                time.sleep(0.1)
        else:
            raise RuntimeError("competition profile failed readiness")
        yield url
    finally:
        proc.terminate()
        proc.wait(timeout=10)
        proc.stderr.close()


def test_competition_cli_reads_release_for_new_users_and_rolls_back(tmp_path):
    params = asdict(
        RetrievalPolicy().changed(diagnostic_weight=0.35, observation_weight=0.8).search
    )
    artifact = tmp_path / "fixture-only.json"
    artifact.write_text(
        json.dumps({"status": "released", "policy": params, "version": digest(params)})
    )
    fallback = digest(asdict(RetrievalPolicy().changed(diagnostic_weight=0.0).search))
    candidate = digest(
        asdict(RetrievalPolicy().changed(diagnostic_weight=0.0, history_chain=2).search)
    )
    embeddings = ThreadingHTTPServer(("127.0.0.1", 0), Embeddings)
    thread = Thread(target=embeddings.serve_forever, daemon=True)
    thread.start()
    try:
        for i, (release, version) in enumerate(
            (
                (artifact, digest(params)),
                (artifact, digest(params)),
                (None, fallback),
                (None, candidate),
            )
        ):
            with server(tmp_path / "memory.db", embeddings, release, candidate=i == 3) as url:
                if i == 3:
                    body = {
                        "user_id": "new-3",
                        "session_id": "s",
                        "request_id": "capture",
                        "messages": [
                            {
                                "role": "tool",
                                "content": "[observed call stack]\n"
                                '  File "a.py", line 1, in cache\n'
                                '  File "b.py", line 2, in load',
                            }
                        ],
                    }
                    add = Request(
                        url + "/add",
                        data=json.dumps(body).encode(),
                        headers={
                            "Content-Type": "application/json",
                            "Authorization": "Bearer boot-test",
                        },
                    )
                    with urlopen(add, timeout=8) as response:
                        assert json.load(response)["success"]
                req = Request(
                    url + "/search",
                    data=json.dumps(
                        {"query": "cache bug", "user_id": f"new-{i}", "top_k": 3}
                    ).encode(),
                    headers={
                        "Content-Type": "application/json",
                        "Authorization": "Bearer boot-test",
                    },
                )
                with urlopen(req, timeout=8) as response:
                    result = json.load(response)
                    assert result["policy_version"] == version
                    if i == 3:
                        assert "implementation=b.py::load @" in result["data"][0]["content"]
    finally:
        embeddings.shutdown()
        embeddings.server_close()
        thread.join()
