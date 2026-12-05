"""在比赛 HTTP 入口重放历史，并在独立进程的实验中观测判别器。"""

from contextlib import ExitStack
from time import perf_counter
from unittest.mock import patch

from fastapi.testclient import TestClient

from dmsa.gradient.integrated import IntegratedRSI
from dmsa.gradient.policy import RetrievalPolicy
from dmsa.mcp_server.http.app import create_app
from dmsa.memory import CodingMemory
from dmsa.memory.coding import retrieval


def _http(turns, case, mode, root, *, diagnostic=0.0, observation=0.0, trace=None, applicability=0):
    policy = RetrievalPolicy().changed(
        history_chain=mode,
        diagnostic_weight=diagnostic,
        observation_weight=observation,
        applicability=applicability,
    )
    mem = CodingMemory(root / "mem.db", policy=policy.search)
    try:
        with TestClient(
            create_app(mem, "local-trial", IntegratedRSI(mem, frozen=policy)),
            headers={"Authorization": "Bearer local-trial"},
        ) as client:
            scope = {"user_id": "trial", "repo": case["repo"]}
            started = perf_counter()
            for turn in turns:
                resp = client.post(
                    "/add",
                    json={
                        **scope,
                        **{k: turn[k] for k in ("request_id", "session_id", "messages")},
                    },
                )
                resp.raise_for_status()
            ms = (perf_counter() - started) * 1000 / max(1, len(turns))
            started = perf_counter()
            with ExitStack() as stack:
                if trace is not None:

                    def instrument(fn, label):
                        def run(*args):
                            enabled = (
                                bool(
                                    args[3]
                                    and args[4].diagnostic_weight
                                    and retrieval.BUG.search(args[2])
                                )
                                if label == "named"
                                else True
                            )
                            notes = fn(*args)
                            trace[label] = {"triggered": enabled, "notes": len(notes)}
                            return notes

                        return run

                    for name, label in (("discriminate", "named"), ("condition_notes", "observed")):
                        trace[label] = {"triggered": False, "notes": 0}
                        stack.enter_context(
                            patch.object(
                                retrieval, name, instrument(getattr(retrieval, name), label)
                            )
                        )
                resp = client.post("/search", json={**scope, "query": case["query"], "top_k": 5})
            resp.raise_for_status()
            return (
                "\n".join(r["content"] for r in resp.json()["data"]),
                ms,
                (perf_counter() - started) * 1000,
            )
    finally:
        mem.close()
