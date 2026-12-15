"""多条读取路径的一致性: 事实视图、普通检索、历史回看、有效日、HTTP / MCP / RSI 入口与开关回退."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

from fastapi.testclient import TestClient

from dmsa.gradient.integrated import IntegratedRSI
from dmsa.gradient.policy import RetrievalPolicy
from dmsa.mcp_server.coding_memory import CodingMemoryMCPServer
from dmsa.mcp_server.http.app import create_app
from dmsa.memory import CodingMemory
from tests.coding_memory_mcp_support import call_tool
from tests.support_state_support import (
    CANCELLATION,
    POLICY,
    TRIP,
    add,
    body,
    client,
    find,
    http_add,
    http_find,
    memory,
)

PARIS = "Alice lives in Paris."
BERLIN = "Alice moved to Berlin."
FACT_QUESTION = "Where does Alice live?"
GENERAL_QUESTION = "What is the current city of residence of Alice?"


def moved(mem: CodingMemory, user: str = "u", repo: str = "") -> None:
    """写入一次搬迁: 先住巴黎, 后搬到柏林."""
    add(mem, "paris", PARIS, user=user, repo=repo)
    add(mem, "move", BERLIN, user=user, repo=repo)


def test_two_phrasings_of_a_move_agree_on_the_current_city(tmp_path: Path) -> None:
    """正常路径: 事实视图问法与普通检索问法都只交付柏林, 不再一个柏林一个巴黎."""
    mem = memory(tmp_path / "a", support_state=1)
    moved(mem)

    assert find(mem, FACT_QUESTION) == [BERLIN]
    assert find(mem, GENERAL_QUESTION)[0] == BERLIN
    assert all(PARIS not in text for text in find(mem, GENERAL_QUESTION))
    mem.close()


def test_history_view_still_returns_the_old_value(tmp_path: Path) -> None:
    """正常路径: 回看第 1 版仍能查到巴黎, 第 2 版起是柏林; 新增内容不倒流进旧版本."""
    http = client(memory(tmp_path / "a", support_state=1))
    http_add(http, "paris", PARIS)
    http_add(http, "move", BERLIN)

    assert PARIS in http_find(http, FACT_QUESTION, known_at_revision=1)
    assert PARIS in http_find(http, GENERAL_QUESTION, known_at_revision=1)
    assert PARIS not in http_find(http, GENERAL_QUESTION, known_at_revision=2)
    assert BERLIN in http_find(http, GENERAL_QUESTION, known_at_revision=2)


def test_http_internal_and_mcp_entries_deliver_the_same(tmp_path: Path) -> None:
    """正常路径: HTTP、内部检索与 stdio MCP 三个入口对同一事实给出一致的现状."""
    path = tmp_path / "a"
    mem = memory(path, support_state=1)
    moved(mem)
    http = client(mem)
    server = CodingMemoryMCPServer(mem, "u", path)

    result = call_tool(server, "dmsa_coding_memory_search", {"query": GENERAL_QUESTION, "top_k": 5})
    mcp_hits = json.loads(result["content"][0]["text"])["hits"]

    assert http_find(http, GENERAL_QUESTION) == find(mem, GENERAL_QUESTION)
    assert [body(hit) for hit in mcp_hits] == find(mem, GENERAL_QUESTION)
    assert all(PARIS not in text for text in find(mem, GENERAL_QUESTION))


def test_rsi_entry_honours_the_switch(tmp_path: Path) -> None:
    """正常路径: 开着 RSI 的 HTTP 入口 (活动 / 冻结策略不携带分项开关) 同样不交付巴黎."""
    frozen = RetrievalPolicy()
    mem = CodingMemory(tmp_path / "a", policy=replace(frozen.search, support_state=1))
    moved(mem)
    http = TestClient(
        create_app(mem, "k", IntegratedRSI(mem, frozen=frozen)), headers={"X-Api-Key": "k"}
    )

    delivered = http_find(http, GENERAL_QUESTION)

    assert delivered
    assert all(PARIS not in text for text in delivered)
    assert any(BERLIN in text for text in delivered)
    mem.close()


def test_valid_day_selects_the_value_in_force(tmp_path: Path) -> None:
    """边界: 有效日落在区间内取区间内的取值, 否则取区间外的现行取值."""
    mem = memory(tmp_path / "a", support_state=1)
    add(mem, "lisbon", "Bob lives in Lisbon.")
    add(mem, "rome", "Bob lives in Rome from 2024-01-01 until 2024-12-31.")

    assert "Bob lives in Rome" in find(mem, "Where does Bob live?", valid_at="2024-06-01")[0]
    later = find(mem, "Where does Bob live?", valid_at="2025-06-01")
    assert all("Rome" not in text for text in later)
    assert "Bob lives in Lisbon" in find(mem, "Where does Bob live?")[0]
    mem.close()


def test_users_and_repos_are_isolated_on_every_path(tmp_path: Path) -> None:
    """边界: 别的用户、别的仓库里的事实与依赖都不参与本作用域的检索与判定."""
    mem = memory(tmp_path / "a", support_state=1)
    moved(mem)
    add(mem, "other-user", "Alice lives in Rome.", user="v")
    add(mem, "other-repo", "Alice lives in Oslo.", repo="other")
    http = client(mem)

    for texts in (
        find(mem, GENERAL_QUESTION, user="v"),
        http_find(http, GENERAL_QUESTION, user="v"),
    ):
        assert any("Rome" in text for text in texts)
        leaked = ("Berlin", "Paris", "Oslo")
        assert all(not any(word in text for word in leaked) for text in texts)
    internal = find(mem, GENERAL_QUESTION, repo="other")
    for texts in (internal, http_find(http, GENERAL_QUESTION, repo="other")):
        assert any("Oslo" in text for text in texts)
        assert all("Berlin" not in text and "Rome" not in text for text in texts)
    assert find(mem, GENERAL_QUESTION) == [BERLIN]


def test_cancelled_policy_is_not_delivered_as_current(tmp_path: Path) -> None:
    """正常路径: 政策被取消后条款不再作现状交付, 取消本身与出差安排仍在."""
    http = client(memory(tmp_path / "a", support_state=1))
    http_add(http, "needs", "Business class needs the trip to be approved.")
    http_add(http, "trip", TRIP)
    http_add(http, "policy", POLICY)

    before = http_find(http, "Can I book business class for this trip?")
    http_add(http, "cancel", CANCELLATION)
    after = http_find(http, "Can I book business class for this trip?")

    assert POLICY in before
    assert POLICY not in after
    assert CANCELLATION in after
    assert TRIP in after
    assert PARIS not in before + after


def test_switch_off_keeps_the_original_behaviour(tmp_path: Path) -> None:
    """回退: 开关关闭时沿用原路径 —— 普通检索照旧召回过期事实, 事实视图照旧两段都给."""
    def run(switch: int) -> tuple[list[str], list[str]]:
        mem = memory(tmp_path / f"on{switch}", support_state=switch)
        moved(mem)
        result = (find(mem, GENERAL_QUESTION), find(mem, FACT_QUESTION))
        mem.close()
        return result

    off_current, off_view = run(0)
    on_current, on_view = run(1)

    assert off_current[:2] == [PARIS, BERLIN]
    assert PARIS in off_view
    assert on_current[:1] == [BERLIN]
    assert all(PARIS not in text for text in on_current)
    assert on_view == [BERLIN]


def test_restart_preserves_consistency_across_paths(tmp_path: Path) -> None:
    """正常路径: 重启后各路径的判定一致 (事实状态来自账本, 不依赖内存缓存)."""
    path = tmp_path / "a"
    mem = memory(path, support_state=1)
    moved(mem)
    before = (find(mem, FACT_QUESTION), find(mem, GENERAL_QUESTION))
    mem.close()

    reopened = memory(path, support_state=1)

    assert (find(reopened, FACT_QUESTION), find(reopened, GENERAL_QUESTION)) == before
    reopened.close()
