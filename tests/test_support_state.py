"""统一核验 resolve_support: 四态、有效日 × 已知版本、未来隔离、作用域、循环、显式决定与重启."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from dmsa.memory import CodingMemory, CodingMemoryValidationError, SupportError
from dmsa.memory.kernel.support_nodes import KIND_LINE, Node, parse_node
from dmsa.memory.kernel.support_state import SupportContext, resolve_support
from tests.support_state_support import (
    CANCELLATION,
    CONCLUSION,
    POLICY,
    QUERY,
    REINSTATEMENT,
    TRIP,
    add,
    bodies,
    find,
    memory,
    mid_of,
    node_for,
    scenario,
    state,
)

PARIS = "Alice lives in Paris."
BERLIN = "Alice moved to Berlin."


def fact_rows(mem: CodingMemory, value: str) -> list[Node]:
    """返回作用域里取值为 ``value`` 的全部事实节点."""
    rows = mem.store.db.execute(
        "SELECT mid,body FROM temporal_facts WHERE user_id='u' AND value=? ORDER BY mid,body",
        (value,),
    ).fetchall()
    return [Node.fact("u", str(row[0]), str(row[1])) for row in rows]


def shown(mem: CodingMemory, node: Node, **extra: Any) -> tuple[str, str]:
    """返回 (状态, 原因)."""
    verdict = mem.resolve_support("u", [node.id], **extra)[node.id]
    return verdict.state.value, verdict.reason


def test_node_ids_round_trip_and_reject_bad_input() -> None:
    """正常 / 异常路径: 各类节点的规范 ID 可还原; 带换行的正文、空作用域与未知类型被拒绝."""
    line = Node.line("u", "m1", "The policy allows business class.")

    assert parse_node(line.id) == line
    assert line.id.startswith(KIND_LINE + "\x1f")
    assert parse_node(Node.fact("u", "m1", PARIS).id).body == PARIS
    assert parse_node(Node.chunk("u#r", "c1").id).key == "c1"
    with pytest.raises(SupportError):
        Node.line("u", "m1", "two\nlines")
    with pytest.raises(SupportError):
        Node.chunk("", "c1")
    with pytest.raises(SupportError):
        Node("guess", "u", "x")
    with pytest.raises(SupportError):
        parse_node("fact\x1fu")
    with pytest.raises(SupportError):
        SupportContext("u", known_rev=-1)


def test_four_states_and_their_reasons(tmp_path: Path) -> None:
    """正常路径: 有效、待补、争议、撤销四种状态各有可区分的原因码."""
    mem = scenario(tmp_path / "a", support_state=1)
    policy = node_for(mem, "policy", POLICY)
    conclusion = node_for(mem, "cite", CONCLUSION)

    assert state(mem, policy) == ("supported", "root", 0)
    add(mem, "conflict", "Carol lives in Lisbon.\nCarol lives in Madrid.")
    for node in fact_rows(mem, "carol") or fact_rows(mem, "lisbon"):
        assert shown(mem, node) == ("disputed", "conflict")
    for node in fact_rows(mem, "madrid"):
        assert shown(mem, node) == ("disputed", "conflict")
        assert len(mem.resolve_support("u", [node.id])[node.id].successors) == 2

    add(mem, "cancel", CANCELLATION)
    assert state(mem, policy) == ("withdrawn", "revoked", 0)
    assert state(mem, conclusion, known_rev=5)[:2] == ("supported", "supported")
    approval = node_for(mem, "approval", "The director approved business class for this trip.")
    mem.decide_support("u", approval, "withdraw", decided_by="director")
    assert state(mem, conclusion) == ("pending", "support_lost", 0)
    mem.close()


def test_fact_superseded_by_later_value_not_by_restatement(tmp_path: Path) -> None:
    """正常路径与边界: 取值被换掉才算被取代; 同一取值的复述全部仍是现行."""
    mem = memory(tmp_path / "a")
    add(mem, "first", f"I like tea.\n{PARIS}")
    add(mem, "second", f"Bob lives in Rome.\n{PARIS}")
    add(mem, "third", f"{PARIS}\nBob lives in Lisbon.")
    paris = fact_rows(mem, "paris")

    assert len(paris) == 3
    for node in paris:
        assert shown(mem, node) == ("supported", "supported")
    assert shown(mem, fact_rows(mem, "rome")[0]) == ("withdrawn", "revoked")

    add(mem, "move", BERLIN)
    for node in paris:
        assert shown(mem, node) == ("withdrawn", "revoked")
    first = Node.fact("u", mid_of(mem, "first"), PARIS)
    assert shown(mem, first, known_rev=1) == ("supported", "supported")
    assert shown(mem, first, known_rev=2) == ("supported", "supported")
    mem.close()


def test_valid_day_and_known_revision_cross(tmp_path: Path) -> None:
    """边界: 有效日决定区间内谁是现行, 已知版本决定当时能看见什么, 两者正交."""
    mem = memory(tmp_path / "a")
    add(mem, "lisbon", "Bob lives in Lisbon.")
    add(mem, "rome", "Bob lives in Rome from 2024-01-01 until 2024-12-31.")
    lisbon, rome = fact_rows(mem, "lisbon")[0], fact_rows(mem, "rome")[0]

    assert shown(mem, rome) == ("withdrawn", "outside_validity")
    assert shown(mem, lisbon) == ("supported", "supported")
    assert shown(mem, rome, valid_at="2024-06-01") == ("supported", "supported")
    assert shown(mem, lisbon, valid_at="2024-06-01") == ("withdrawn", "superseded")
    assert shown(mem, rome, known_rev=1) == ("withdrawn", "not_known_yet")
    assert shown(mem, rome, known_rev=2, valid_at="2024-06-01") == ("supported", "supported")
    with pytest.raises(CodingMemoryValidationError):
        mem.resolve_support("u", [lisbon.id], valid_at="2024-13-01")
    mem.close()


def test_history_does_not_see_later_writes_or_decisions(tmp_path: Path) -> None:
    """正常路径: 回看旧版本时, 后来才写入的搬迁与后来才作出的决定都不倒流."""
    mem = memory(tmp_path / "a")
    add(mem, "paris", PARIS)
    paris = fact_rows(mem, "paris")[0].id
    add(mem, "move", BERLIN)
    mem.decide_support("u", paris, "restore", decided_by="auditor")

    assert shown(mem, Node.fact("u", *paris.split("\x1f")[2:]), known_rev=1)[:1] == ("supported",)
    assert mem.resolve_support("u", [paris])[paris].state.value == "withdrawn"
    mem.close()


def test_later_lines_and_foreign_nodes_are_invisible(tmp_path: Path) -> None:
    """边界: 版本尚未到达的原文行不可见; 别的作用域的节点直接判不可见且不读数据."""
    mem = memory(tmp_path / "a")
    add(mem, "trip", TRIP)
    add(mem, "policy", POLICY)
    trip, policy = node_for(mem, "trip", TRIP), node_for(mem, "policy", POLICY)

    assert mem.resolve_support("u", [trip], known_rev=1)[trip].state.value == "supported"
    later = mem.resolve_support("u", [policy], known_rev=1)[policy]
    assert (later.state.value, later.visible, later.reason) == ("withdrawn", False, "not_known_yet")
    foreign = Node.line("someone-else", "m1", TRIP).id
    found = resolve_support(mem.store.db, SupportContext("u"), [foreign])[foreign]
    assert (found.visible, found.reason) == (False, "scope")
    with pytest.raises(SupportError):
        mem.resolve_support("u", [foreign])
    mem.close()


def test_cycle_without_root_is_pending_and_external_root_revives_branch(tmp_path: Path) -> None:
    """正常路径与边界: 没有独立依据的循环引用不能自证; 环上一旦有独立依据, 合法分支被救活."""
    mem = memory(tmp_path / "a")
    add(mem, "loop", "Loop note one.\nLoop note two.")
    add(mem, "root", "The director approved the loop.")
    one, two = node_for(mem, "loop", "Loop note one."), node_for(mem, "loop", "Loop note two.")
    root = node_for(mem, "root", "The director approved the loop.")

    mem.register_support("u", one, [two], origin="system")
    mem.register_support("u", two, [one], origin="system")
    assert state(mem, one)[0] == "pending"
    assert state(mem, two)[0] == "pending"

    mem.register_support("u", one, [root], origin="explicit")
    assert state(mem, one) == ("supported", "supported", 2)
    assert state(mem, two) == ("supported", "supported", 1)
    mem.close()


def test_explicit_decision_wins_over_complete_support(tmp_path: Path) -> None:
    """正常路径: 直接撤销优先于派生支持, 依据仍完整的结论不会自动复活; 明确恢复后才回来."""
    mem = scenario(tmp_path / "a", support_state=1)
    conclusion = node_for(mem, "cite", CONCLUSION)

    mem.decide_support("u", conclusion, "withdraw", decided_by="auditor")
    assert state(mem, conclusion) == ("withdrawn", "withdraw", 0)
    mem.sync_support("u")
    assert state(mem, conclusion)[0] == "withdrawn"
    mem.decide_support("u", conclusion, "restore", decided_by="auditor")
    assert state(mem, conclusion) == ("supported", "supported", 2)
    with pytest.raises(SupportError):
        mem.decide_support("u", conclusion, "forget", decided_by="auditor")
    with pytest.raises(CodingMemoryValidationError):
        mem.decide_support("u", conclusion, "withdraw", decided_by="")
    with pytest.raises(SupportError):
        mem.decide_support("someone-else", conclusion, "withdraw", decided_by="auditor")
    mem.close()


def test_decision_takes_a_new_scope_revision(tmp_path: Path) -> None:
    """边界: 显式决定占用作用域的一个新版本号, 与 Add 同口径, 之后的 Add 拿到更大的版本."""
    mem = scenario(tmp_path / "a", support_state=1)
    before = mem.store.revision("u")
    trip = node_for(mem, "trip", TRIP)

    mem.decide_support("u", trip, "withdraw", decided_by="user")
    decided = mem.store.revision("u")
    later = add(mem, "later", "A later note.")

    assert (decided, later) == (before + 1, before + 2)
    assert mem.resolve_support("u", [trip], known_rev=before)[trip].state.value == "supported"
    assert state(mem, trip)[0] == "withdrawn"
    mem.close()


def test_policy_status_governs_its_provisions(tmp_path: Path) -> None:
    """正常路径: 主体被取消后条款撤销; 恢复后重新有效且旧状态行被取代; 写明日期的从该日起生效."""
    mem = memory(tmp_path / "a")
    add(mem, "policy", POLICY)
    add(mem, "dated", "The travel budget was suspended on 2025-05-01.")
    add(mem, "budget", "The travel budget covers hotel stays.")
    add(mem, "cancel", CANCELLATION)
    policy = node_for(mem, "policy", POLICY)
    budget = node_for(mem, "budget", "The travel budget covers hotel stays.")
    cancellation = node_for(mem, "cancel", CANCELLATION)

    assert state(mem, policy) == ("withdrawn", "revoked", 0)
    assert state(mem, policy, known_rev=1)[0] == "supported"
    assert mem.resolve_support("u", [policy])[policy].successors == (cancellation,)
    assert state(mem, cancellation) == ("supported", "status", 0)
    assert state(mem, budget, valid_at="2025-04-15")[0] == "supported"
    assert state(mem, budget, valid_at="2025-05-15")[0] == "withdrawn"

    add(mem, "reinstate", REINSTATEMENT)
    assert state(mem, policy)[0] == "supported"
    assert state(mem, cancellation)[1] == "superseded"
    mem.close()


def test_verdicts_survive_restart(tmp_path: Path) -> None:
    """正常路径: 关闭重开后判定与检索结果一致 (判定从账本重放, 不依赖内存状态)."""
    path = tmp_path / "a"
    mem = scenario(path, support_state=1)
    add(mem, "cancel", CANCELLATION)
    conclusion = node_for(mem, "cite", CONCLUSION)
    before = (state(mem, conclusion), find(mem, QUERY))
    mem.close()

    reopened = memory(path, support_state=1)
    assert (state(reopened, conclusion), find(reopened, QUERY)) == before
    assert all("no longer current" not in text for text in before[1])
    assert POLICY not in before[1]
    assert CANCELLATION in before[1]
    assert bodies(reopened.search(QUERY, "u", 8)) == before[1]
    reopened.close()
