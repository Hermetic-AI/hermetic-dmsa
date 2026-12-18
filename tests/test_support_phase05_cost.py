"""05 计时和模拟模型计数，仅读取本地测试夹具。"""

import logging
from collections import Counter
from statistics import median
from time import perf_counter

import pytest
from fastapi.testclient import TestClient

from dmsa.gradient.integrated import IntegratedRSI
from dmsa.gradient.model_advisor import ModelAssistedPolicyProposer
from dmsa.mcp_server.http.app import create_app
from dmsa.memory.coding import search_flow, storage_write
from dmsa.memory.kernel import support_state
from tests.support_state_support import CONCLUSION, POLICY, QUERY, TRIP, add, memory
from tests.test_model_advisor import _ChatClient


@pytest.mark.parametrize("models", [False, True])
def test_model_calls(tmp_path, monkeypatch, models):
    """构造两次有标签的缺上下文反馈，替换决策和说明客户端。"""
    monkeypatch.setattr(_ChatClient, "close", lambda self: None, raising=False)
    decision = _ChatClient('{"candidate_indices":[0]}')
    explanation = _ChatClient("test")
    monkeypatch.setattr(
        ModelAssistedPolicyProposer,
        "from_environment",
        lambda: ModelAssistedPolicyProposer(decision, explanation),
    )
    mem = memory(tmp_path / "d", neighbor_window=0)
    rsi = IntegratedRSI(mem, models=models)
    with TestClient(create_app(mem, "local", rsi), headers={"X-Api-Key": "local"}) as client:
        msg = {"role": "assistant", "content": "anchor " + "a " * 1000 + "target evidence"}
        assert (
            client.post(
                "/add",
                json={"user_id": "u", "session_id": "s", "request_id": "r", "messages": [msg]},
            ).status_code
            == 200
        )
        relevant = mem.search("target evidence", "u", 5)[0].id
        for i in range(2):
            tid = f"task-{i}"
            result = client.post(
                "/search", json={"user_id": "u", "query": "anchor", "task_id": tid}
            ).json()
            if not i:
                assert not decision.calls
                assert not explanation.calls
            trace = result["trace_id"]
            rsi.record_task_result("u", tid, trace, "failure")
            response = client.post(
                "/feedback",
                json={
                    "user_id": "u",
                    "trace_id": trace,
                    "outcome": "failure",
                    "kind": "missing_context",
                    "relevant_ids": [relevant],
                },
            )
            assert response.status_code == 200
            assert (len(decision.calls), len(explanation.calls)) == (
                i * int(models),
                i * int(models),
            )
    mem.close()


@pytest.mark.parametrize("level", [0, 1, 2])
def test_costs(tmp_path, monkeypatch, level):
    """五次新库，统计第三次写入和第一次搜索，嵌套计时。"""
    costs = Counter()

    def wrap(module, name):
        original = getattr(module, name)

        def measured(*args, **kwargs):
            start = perf_counter()
            result = original(*args, **kwargs)
            costs[name] += (perf_counter() - start) * 1000
            return result

        monkeypatch.setattr(module, name, measured)

    wrap(storage_write, "index_claims")
    wrap(search_flow, "sync_support")
    wrap(support_state, "solve")
    samples = []
    for i in range(5):
        mem = memory(tmp_path / str(i), support_state=level)
        add(mem, "a", TRIP)
        add(mem, "b", POLICY)
        costs.clear()
        start = perf_counter()
        add(mem, "c", CONCLUSION + "\nThis is because " + POLICY)
        costs["add"] = (perf_counter() - start) * 1000
        assert not costs["sync_support"]
        start = perf_counter()
        mem.search(QUERY, "u", 5)
        costs["search"] = (perf_counter() - start) * 1000
        assert bool(costs["sync_support"]) == (level == 2)
        assert bool(costs["solve"]) == (level > 0)
        samples.append(costs.copy())
        mem.close()
    logging.getLogger(__name__).info(
        "level=%s ms=%s",
        level,
        {
            key: round(median(s[key] for s in samples), 3)
            for key in ("add", "index_claims", "sync_support", "solve", "search")
        },
    )
