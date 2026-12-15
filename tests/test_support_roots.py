"""来源根: 与原件同源的转述不算独立支持 (任务书步骤 2「转载不算独立支持」).

设计演示表第 3 行: P 被撤销后 T 与 A 仍有效, C 保留; P 的转述 P2 与 P 同源, 不能单独支撑。
程序无法从文字相似证明同源, 所以同源要由登记时声明的来源根给出; 没有声明的两行按各自
的来源处理。读取重放、独立全量重算与增量索引三处实现必须给出同一结论。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from dmsa.memory import SupportError
from dmsa.memory.kernel.support_groups import ORIGIN_EXPLICIT
from dmsa.memory.kernel.support_nodes import Node
from dmsa.memory.kernel.support_state import SupportContext, SupportVerdict, resolve_support
from tests.support_state_support import (
    APPROVAL,
    CONCLUSION,
    POLICY,
    TRIP,
    add,
    node_for,
    scenario,
)

RESTATEMENT = "The employee policy permits business class for senior employees."


def verdict(mem, node: str, known_rev: int | None = None) -> SupportVerdict:
    """只以结论为种子做统一核验 (前提与来源根的判定由闭包加载)."""
    context = SupportContext("u", known_rev=known_rev)
    return resolve_support(mem.store.db, context, [node])[node]


def agree(mem, node: str) -> SupportVerdict:
    """要求三处实现一致后返回读取重放的判定."""
    replay = verdict(mem, node)
    mem.sync_support("u")
    assert mem.verify_support_index("u")["consistent"] is True
    return replay


def withdraw_both_bases(mem) -> None:
    """撤销特批与政策原件: 两行引用登记的两组都不再完整."""
    mem.decide_support("u", node_for(mem, "approval", APPROVAL), "withdraw", decided_by="d")
    mem.decide_support("u", node_for(mem, "policy", POLICY), "withdraw", decided_by="auditor")


def test_restatement_sharing_a_source_root_is_not_independent_support(tmp_path: Path) -> None:
    """正常路径: 转述那一组声明与原件同源, 原件撤销后它不能再支撑结论; 恢复后回来."""
    mem = scenario(tmp_path / "a", support_state=1)
    add(mem, "repost", RESTATEMENT)
    conclusion = node_for(mem, "cite", CONCLUSION)
    trip, policy = node_for(mem, "trip", TRIP), node_for(mem, "policy", POLICY)
    restated = node_for(mem, "repost", RESTATEMENT)
    mem.register_support(
        "u", conclusion, [trip, restated], origin=ORIGIN_EXPLICIT, root=[trip, policy]
    )
    known = mem.store.revision("u")

    assert len(agree(mem, conclusion).groups) == 3  # 两行引用各一组 + 转述那一组

    withdraw_both_bases(mem)

    after = agree(mem, conclusion)
    assert (after.state.value, after.groups) == ("pending", ())
    # 撤销之前的版本仍按当时判断: 三组都完整。
    earlier = verdict(mem, conclusion, known_rev=known)
    assert (earlier.state.value, len(earlier.groups)) == ("supported", 3)

    mem.decide_support("u", policy, "restore", decided_by="auditor")
    assert len(agree(mem, conclusion).groups) == 2  # (政策 且 出差) 与同源的转述
    mem.close()


def test_undeclared_restatement_counts_as_its_own_source(tmp_path: Path) -> None:
    """对照: 没有声明同源时, 程序不能从文字相似断定它是转述 —— 结论仍由那一组支撑."""
    mem = scenario(tmp_path / "a", support_state=1)
    add(mem, "repost", RESTATEMENT)
    conclusion = node_for(mem, "cite", CONCLUSION)
    trip, restated = node_for(mem, "trip", TRIP), node_for(mem, "repost", RESTATEMENT)
    mem.register_support("u", conclusion, [trip, restated], origin=ORIGIN_EXPLICIT)

    withdraw_both_bases(mem)

    after = agree(mem, conclusion)
    assert after.state.value == "supported"
    assert len(after.groups) == 1
    assert set(after.groups[0]) == {trip, restated}
    mem.close()


def test_source_roots_must_exist_in_the_scope(tmp_path: Path) -> None:
    """异常路径: 查无实据的节点不能当来源根 (与前提同一口径), 也不接受别的作用域的根."""
    mem = scenario(tmp_path / "a", support_state=1)
    conclusion = node_for(mem, "cite", CONCLUSION)
    trip = node_for(mem, "trip", TRIP)
    policy_mid = node_for(mem, "policy", POLICY).split("\x1f")[2]
    missing = Node.line("u", policy_mid, "Not in the message.")

    with pytest.raises(SupportError):
        mem.register_support("u", conclusion, [trip], origin=ORIGIN_EXPLICIT, root=[missing])
    foreign = Node.line("someone-else", "mid", "The employee policy allows business class.")
    with pytest.raises(SupportError):
        mem.register_support("u", conclusion, [trip], origin=ORIGIN_EXPLICIT, root=[foreign])
    assert len(verdict(mem, conclusion).groups) == 2
    mem.close()
