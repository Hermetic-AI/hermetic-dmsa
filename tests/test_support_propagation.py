"""增量失效传播: 局部重算 = 独立全量重算 = 读取重放; 重复、重启、中断与旧库.

场景 (见 ``scenario``): 结论 C 有两组依据 —— (政策 P 且 出差 T) 或 (特批 A); 另有一条
最终结论 F 只依赖 C。三级链: 根 (P / T / A) → C → F。
"""

from __future__ import annotations

import sqlite3
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from dmsa.memory.kernel import support_load, support_propagate
from dmsa.memory.kernel.support_citations import index_citations
from dmsa.memory.kernel.support_progress_store import read_progress, write_progress
from dmsa.memory.kernel.support_rebuild import graph_nodes, rebuild_support
from dmsa.memory.kernel.support_state import SupportContext, resolve_support
from dmsa.memory.kernel.support_store import all_groups, groups_of
from tests.support_state_support import (
    APPROVAL,
    CANCELLATION,
    CONCLUSION,
    POLICY,
    QUERY,
    REINSTATEMENT,
    TRIP,
    add,
    find,
    memory,
    node_for,
    scenario,
)

FINAL = "Booking is confirmed for the trip."
CITED = f"{FINAL}\nThis is because {CONCLUSION[:-1].lower()}."


class Chain:
    """三级依赖链: P / T / A → C → F, 带「三处实现逐节点比对」的辅助."""

    def __init__(self, path: Path) -> None:
        self.mem = scenario(path, support_state=1)
        add(self.mem, "final", CITED)
        index_citations(self.db, "u")
        self.approval = node_for(self.mem, "approval", APPROVAL)
        self.policy = node_for(self.mem, "policy", POLICY)
        self.trip = node_for(self.mem, "trip", TRIP)
        self.conclusion = node_for(self.mem, "cite", CONCLUSION)
        self.final = node_for(self.mem, "final", FINAL)

    @property
    def db(self) -> sqlite3.Connection:
        return self.mem.store.db

    def nodes(self) -> list[str]:
        return graph_nodes(all_groups(self.db, "u", 99))

    def replay(self) -> dict[str, str]:
        verdicts = resolve_support(self.db, SupportContext("u"), self.nodes())
        return {node: verdicts[node].state.value for node in self.nodes()}

    def indexed(self) -> dict[str, str]:
        rows = self.db.execute("SELECT node,state FROM support_current WHERE user_id='u'")
        return {str(row[0]): str(row[1]) for row in rows}

    def rebuilt(self) -> dict[str, str]:
        return {node: value[0].value for node, value in rebuild_support(self.db, "u").items()}

    def agree(self) -> dict[str, str]:
        """先做一次增量同步, 再要求三处实现逐节点一致; 一致时返回状态表."""
        self.mem.sync_support("u")
        replay, indexed, rebuilt = self.replay(), self.indexed(), self.rebuilt()
        assert indexed == rebuilt, "增量累加器与独立全量重算不一致"
        assert replay == rebuilt, "读取重放与独立全量重算不一致"
        assert set(rebuilt) == set(self.nodes())
        return rebuilt


def test_incremental_matches_rebuild_and_replay_at_every_step(tmp_path: Path) -> None:
    """正常路径: 多级失效传播的每一步, 增量、独立全量重算与读取重放逐节点一致."""
    chain = Chain(tmp_path / "a")

    assert chain.agree()[chain.final] == "supported"
    chain.mem.decide_support("u", chain.approval, "withdraw", decided_by="director")
    assert chain.agree()[chain.final] == "supported"  # 另一组依据 (P 且 T) 仍完整

    add(chain.mem, "cancel", CANCELLATION)
    states = chain.agree()
    assert (states[chain.policy], states[chain.conclusion], states[chain.final]) == (
        "withdrawn",
        "pending",
        "pending",
    )
    assert states[chain.trip] == "supported"  # 必须用例: 出差安排仍在

    chain.mem.decide_support("u", chain.approval, "restore", decided_by="director")
    assert chain.agree()[chain.final] == "supported"
    add(chain.mem, "reinstate", REINSTATEMENT)
    assert chain.agree()[chain.policy] == "supported"
    assert chain.mem.verify_support_index("u")["consistent"] is True
    chain.mem.close()


def test_sync_touches_only_the_downstream_closure(tmp_path: Path) -> None:
    """成本: 无关写入不触碰任何节点; 撤销一个前提只重算它和它的下游, 不动旁支."""
    chain = Chain(tmp_path / "a")

    first: dict[str, Any] = chain.mem.sync_support("u")
    assert (first["rebuilt"], first["touched"]) == (True, len(chain.nodes()))
    idle = chain.mem.sync_support("u")
    assert (idle["rebuilt"], idle["touched"], idle["changed"]) == (False, 0, 0)

    add(chain.mem, "unrelated", "The cafeteria is closed on Fridays.")
    unrelated = chain.mem.sync_support("u")
    assert (unrelated["touched"], unrelated["changed"]) == (0, 0)

    chain.mem.decide_support("u", chain.trip, "withdraw", decided_by="user")
    touched = chain.mem.sync_support("u")
    assert touched["seeds"] == 1
    assert touched["touched"] == len({chain.trip, chain.conclusion, chain.final})
    assert touched["changed"] == len({chain.trip, chain.conclusion})
    assert chain.agree()[chain.final] == "supported"
    chain.mem.close()


def test_sync_resumes_after_restart_without_duplicates(tmp_path: Path) -> None:
    """正常路径: 更新后重启, 累加器从已保存的进度继续; 重复 Add 不产生重复支持."""
    path = tmp_path / "a"
    chain = Chain(path)
    chain.mem.sync_support("u")
    groups = len(all_groups(chain.db, "u", 99))
    chain.mem.close()

    reopened = memory(path, support_state=1)
    assert read_progress(reopened.store.db, "u") is not None
    after = reopened.sync_support("u")
    assert (after["rebuilt"], after["touched"]) == (False, 0)
    assert len(all_groups(reopened.store.db, "u", 99)) == groups
    assert reopened.verify_support_index("u")["consistent"] is True
    reopened.close()


def both_groups_fail(chain: Chain) -> None:
    """让 C 的两组依据都缺前提: 撤销出差安排与特批."""
    chain.mem.decide_support("u", chain.trip, "withdraw", decided_by="user")
    chain.mem.decide_support("u", chain.approval, "withdraw", decided_by="director")


def test_interrupted_or_stale_progress_is_repaired(tmp_path: Path) -> None:
    """异常路径: 进度落后于实际 (模拟同步中断) 时, 下一次同步追平并保持一致."""
    chain = Chain(tmp_path / "a")
    chain.mem.sync_support("u")
    both_groups_fail(chain)
    progress = read_progress(chain.db, "u")
    assert progress is not None
    write_progress(chain.db, "u", replace(progress, synced_rev=progress.synced_rev - 1))

    report: dict[str, Any] = chain.mem.sync_support("u")

    assert report["rebuilt"] is False
    assert report["changed"] > 0
    assert chain.agree()[chain.final] == "pending"
    forced = chain.mem.sync_support("u", force=True)
    assert (forced["rebuilt"], forced["touched"]) == (True, len(chain.nodes()))
    assert chain.agree()[chain.final] == "pending"
    chain.mem.close()


def test_database_without_progress_or_with_new_day_rebuilds(tmp_path: Path) -> None:
    """边界: 旧库没有任何累加器进度、或跨了日期 (有效期随日历变化) 时整体重建."""
    chain = Chain(tmp_path / "a")

    fresh = chain.mem.sync_support("u")

    assert fresh["rebuilt"] is True
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    report = support_propagate.sync_support(chain.db, "u", day=yesterday)
    assert (report.rebuilt, report.touched) == (True, len(chain.nodes()))
    assert chain.agree()[chain.final] == "supported"
    chain.mem.close()


def test_closure_overflow_falls_back_to_whole_graph(tmp_path: Path, monkeypatch) -> None:
    """边界: 下游闭包超过上限时退回整图, 结果仍与独立全量重算一致."""
    chain = Chain(tmp_path / "a")
    chain.mem.sync_support("u")
    monkeypatch.setattr(support_propagate, "MAX_AFFECTED", 1)
    both_groups_fail(chain)

    report: dict[str, Any] = chain.mem.sync_support("u")

    assert report["overflow"] is True
    assert report["touched"] == len(chain.nodes())
    assert chain.agree()[chain.final] == "pending"
    chain.mem.close()


def test_index_does_not_inherit_the_read_path_neighborhood_limit(
    tmp_path: Path, monkeypatch
) -> None:
    """边界: 读取路径的邻域上限不能带进索引.

    读取路径超出上限的节点一律按待补处理 (宁可不交付); 累加器是可重建的索引, 整图
    同步必须覆盖每个节点 —— 否则大图里排在后面的节点会被写成待补 (误停), 2220 个
    节点的图上有 2079 个。增量同步只给受影响的节点算自身判定, 根本不经过读取路径
    的邻域加载: 这里让那个加载直接报错, 同步照样完成且与全量重算一致。
    """
    chain = Chain(tmp_path / "a")
    chain.mem.sync_support("u")
    monkeypatch.setattr(support_load, "load_graph", None)
    chain.mem.decide_support("u", chain.approval, "withdraw", decided_by="director")

    report: dict[str, Any] = chain.mem.sync_support("u")

    assert report["rebuilt"] is False
    assert chain.indexed() == chain.rebuilt()
    assert chain.mem.verify_support_index("u")["consistent"] is True
    chain.mem.close()


def test_directly_withdrawn_conclusion_is_not_revived_by_its_groups(tmp_path: Path) -> None:
    """误停与漏停的边界: 结论本身被撤销后, 前提恢复也不会让它自动复活."""
    chain = Chain(tmp_path / "a")
    chain.mem.decide_support("u", chain.final, "withdraw", decided_by="auditor")
    both_groups_fail(chain)
    chain.mem.decide_support("u", chain.trip, "restore", decided_by="user")

    states = chain.agree()

    assert states[chain.final] == "withdrawn"
    assert states[chain.conclusion] == "supported"
    chain.mem.close()


def any_upstream_failure_rule(db: sqlite3.Connection, nodes: list[str]) -> dict[str, str]:
    """对照规则「任一上游失效就停」: 不分组, 结论的任一前提不有效就待补."""
    verdicts = resolve_support(db, SupportContext("u"), nodes)
    premises = {
        node: {
            member
            for group in groups_of(db, "u", [node], 99).get(node, [])
            for member in group.premises
        }
        for node in nodes
    }
    states = {node: verdicts[node].state.value for node in nodes}
    for _ in nodes:
        for node in nodes:
            if premises[node] and states[node] != "withdrawn":
                failed = any(states[member] != "supported" for member in premises[node])
                states[node] = "pending" if failed else "supported"
    return states


def test_stop_policies_differ_only_where_they_should(tmp_path: Path) -> None:
    """对照: 全停 (开关关闭不拦) / 完整证明组 (现行规则) / 任一上游失效就停."""
    def deliver(switch: int, fail: bool) -> list[str]:
        mem = scenario(tmp_path / f"on{switch}{fail}", support_state=switch)
        add(mem, "final", CITED)
        if fail:
            mem.decide_support("u", node_for(mem, "trip", TRIP), "withdraw", decided_by="user")
            mem.decide_support("u", node_for(mem, "approval", APPROVAL), "withdraw", decided_by="d")
        else:
            mem.decide_support("u", node_for(mem, "approval", APPROVAL), "withdraw", decided_by="d")
        return find(mem, QUERY)

    def delivers(switch: int, fail: bool) -> bool:
        """检索订票问题时, 结论行有没有作为现状交付."""
        return any(CONCLUSION in text for text in deliver(switch, fail))

    # 两组依据都缺前提: 规则说 C 待补。全停 (开关关闭) 照旧交付, 现行规则不交付。
    assert delivers(0, True) is True
    assert delivers(1, True) is False
    # 只缺一组: 现行规则保留 C (另一组完整)。
    assert delivers(1, False) is True
    chain = Chain(tmp_path / "a")
    chain.mem.decide_support("u", chain.approval, "withdraw", decided_by="director")
    grouped = chain.agree()
    strict = any_upstream_failure_rule(chain.db, chain.nodes())
    assert grouped[chain.conclusion] == "supported"
    assert strict[chain.conclusion] == "pending"
    chain.mem.close()
