"""依赖登记与显式因果引用物化: 组内全必需、组间任选、幂等、作用域与版本可见性."""

from __future__ import annotations

from pathlib import Path

import pytest

from dmsa.memory import SupportError
from dmsa.memory.kernel.support_citations import citation_clauses, index_citations
from dmsa.memory.kernel.support_groups import (
    ORIGIN_EXPLICIT,
    register_group,
    revoke_group,
)
from dmsa.memory.kernel.support_nodes import Node
from dmsa.memory.kernel.support_store import all_groups, groups_of
from tests.support_state_support import (
    APPROVAL,
    CONCLUSION,
    POLICY,
    TRIP,
    add,
    memory,
    node_for,
    scenario,
    state,
)


def test_register_group_supports_conclusion_and_is_idempotent(tmp_path: Path) -> None:
    """正常路径: 登记一条完整理由后结论有效; 同版本重复登记不产生第二组."""
    mem = scenario(tmp_path / "a", support_state=1)
    conclusion, policy = node_for(mem, "cite", CONCLUSION), node_for(mem, "policy", POLICY)

    third = mem.register_support("u", conclusion, [policy], origin=ORIGIN_EXPLICIT)
    again = mem.register_support("u", conclusion, [policy], origin=ORIGIN_EXPLICIT)

    assert third == again
    assert state(mem, conclusion) == ("supported", "supported", 3)
    assert len(all_groups(mem.store.db, "u", 99)) == 3  # 两行引用各一组 + 这里登记的一组
    mem.close()


def test_alternative_groups_keep_conclusion_when_one_basis_is_withdrawn(tmp_path: Path) -> None:
    """边界: 同一结论两组依据, 撤销其中一组的成员后结论仍有效, 依据换成另一组."""
    mem = scenario(tmp_path / "a", support_state=1)
    conclusion, policy = node_for(mem, "cite", CONCLUSION), node_for(mem, "policy", POLICY)
    before = mem.resolve_support("u", [conclusion])[conclusion]

    assert len(before.groups) == 2
    mem.decide_support("u", policy, "withdraw", decided_by="auditor")
    after = mem.resolve_support("u", [conclusion])[conclusion]

    assert after.state.value == "supported"
    assert after.groups == ((node_for(mem, "approval", APPROVAL),),)
    mem.close()


def test_register_group_rejects_invalid_input(tmp_path: Path) -> None:
    """异常路径: 跨作用域、不存在的节点、自引用、超前版本、未知来源都拒绝."""
    mem = scenario(tmp_path / "a", support_state=1)
    conclusion, policy = node_for(mem, "cite", CONCLUSION), node_for(mem, "policy", POLICY)
    foreign = Node.chunk("other", "no-such-chunk")

    with pytest.raises(SupportError):
        mem.register_support("u", conclusion, [foreign], origin=ORIGIN_EXPLICIT)
    with pytest.raises(SupportError):
        mem.register_support(
            "u", "line\x1fu\x1fmissing\x1fno such line", [policy], origin=ORIGIN_EXPLICIT
        )
    with pytest.raises(SupportError):
        mem.register_support("u", conclusion, [conclusion], origin=ORIGIN_EXPLICIT)
    with pytest.raises(SupportError):
        mem.register_support("u", conclusion, [policy], origin=ORIGIN_EXPLICIT, known_rev=99)
    with pytest.raises(SupportError):
        mem.register_support("u", conclusion, [policy], origin="guess")
    claim = Node("claim", "u", "c1")
    with pytest.raises(SupportError):
        register_group(mem.store.db, "u", claim, [policy], origin=ORIGIN_EXPLICIT)
    mem.close()


def test_register_group_enforces_member_bounds(tmp_path: Path) -> None:
    """边界: 一组最多容纳 16 个成员, 多一个就拒绝 (说明调用方把整段对话当成一个理由)."""
    from dmsa.memory.kernel.support_groups import MAX_MEMBERS

    mem = memory(tmp_path / "a")
    lines = [f"Meeting note number {index}." for index in range(MAX_MEMBERS + 1)]
    add(mem, "notes", "\n".join(lines))
    add(mem, "summary", "The notes are complete.")
    conclusion = node_for(mem, "summary", "The notes are complete.")
    premises = [node_for(mem, "notes", line) for line in lines]

    mem.register_support("u", conclusion, premises[:MAX_MEMBERS], origin=ORIGIN_EXPLICIT)
    with pytest.raises(SupportError):
        mem.register_support("u", conclusion, premises, origin=ORIGIN_EXPLICIT)
    with pytest.raises(SupportError):
        mem.register_support("u", conclusion, [], origin=ORIGIN_EXPLICIT)
    mem.close()


def test_citation_materializes_once_and_only_from_its_revision(tmp_path: Path) -> None:
    """正常路径: 独占一行的因果引用物化成一组; 重复扫描幂等; 边只从引用的版本起可见."""
    mem = memory(tmp_path / "a")
    add(mem, "trip", TRIP)
    add(mem, "policy", POLICY)
    cited = add(
        mem,
        "cite",
        f"{CONCLUSION}\nThis is because {POLICY[:-1]} and {TRIP[0].lower() + TRIP[1:-1]}.",
    )
    conclusion = node_for(mem, "cite", CONCLUSION)

    assert index_citations(mem.store.db, "u") == 1
    assert index_citations(mem.store.db, "u") == 0
    assert state(mem, conclusion)[:2] == ("supported", "supported")
    assert state(mem, conclusion, known_rev=cited - 1) == ("withdrawn", "not_known_yet", 0)
    assert citation_clauses("This is because Alice lives in Paris.") == ("Alice lives in Paris",)
    assert citation_clauses("Paris is nice because it is old.") == ()
    mem.close()


def test_citation_needs_every_clause_to_resolve(tmp_path: Path) -> None:
    """异常路径: 任一子句对不上就整条放弃; 两段文字相似不构成引用."""
    mem = memory(tmp_path / "a")
    add(mem, "trip", TRIP)
    add(mem, "policy", POLICY)
    add(mem, "dangling", f"{CONCLUSION}\nThis is because the moon is made of cheese.")
    add(mem, "alike", POLICY)

    assert index_citations(mem.store.db, "u") == 0
    assert all_groups(mem.store.db, "u", 99) == []
    mem.close()


def test_citation_only_uses_premises_known_in_the_same_scope(tmp_path: Path) -> None:
    """边界: 别的作用域里的前提、以及引用之后才写入的前提, 都不会被引用匹配."""
    mem = memory(tmp_path / "a")
    add(mem, "trip", TRIP, repo="other")
    add(mem, "policy", POLICY)
    add(mem, "cite", f"{CONCLUSION}\nThis is because {POLICY[:-1]} and {TRIP[:-1]}.")
    add(mem, "early", f"Decision note.\nThis is because {APPROVAL[:-1]}.")
    add(mem, "approval", APPROVAL)

    assert index_citations(mem.store.db, "u") == 0
    assert index_citations(mem.store.db, "u") == 0
    assert state(mem, node_for(mem, "early", "Decision note."))[2] == 0
    mem.close()


def test_revoke_group_hides_edge_from_that_revision(tmp_path: Path) -> None:
    """正常路径: 撤销一条依赖边后, 从该版本起不再可见, 更早的回看不受影响."""
    mem = scenario(tmp_path / "a", support_state=1)
    db = mem.store.db
    conclusion = node_for(mem, "cite", CONCLUSION)
    assert index_citations(db, "u") == 2
    group = next(item for item in all_groups(db, "u", 99) if item.conclusion == conclusion)
    written, revision = group.known_rev, mem.store.revision("u")

    def visible(known: int) -> list[str]:
        found = groups_of(db, "u", [conclusion], known).get(conclusion, [])
        return [item.group_id for item in found]

    assert revoke_group(db, "u", group.group_id, revision=revision) is True
    assert revoke_group(db, "u", group.group_id, revision=revision) is False
    assert sorted(visible(written)) == sorted(
        item.group_id for item in all_groups(db, "u", written) if item.conclusion == conclusion
    )
    remaining = visible(revision)
    assert group.group_id not in remaining
    assert len(remaining) == 1
    with pytest.raises(SupportError):
        revoke_group(db, "u", group.group_id, revision=99)
    mem.close()


def test_delete_scope_clears_dependencies_decisions_and_status(tmp_path: Path) -> None:
    """正常路径: 清理作用域后依赖、显式决定与状态行一并清掉, 重新写入不会继承旧状态."""
    mem = scenario(tmp_path / "a", support_state=1)
    add(mem, "cancel", "The employee policy was cancelled last week.")
    mem.decide_support("u", node_for(mem, "trip", TRIP), "withdraw", decided_by="user")
    mem.sync_support("u")
    tables = (
        "support_groups",
        "support_members",
        "support_decisions",
        "support_current",
        "support_progress",
        "support_status",
    )

    mem.delete_scope("u")

    db = mem.store.db
    for table in tables:
        assert db.execute(f"SELECT COUNT(*) FROM {table} WHERE user_id='u'").fetchone()[0] == 0
    add(mem, "policy", POLICY)
    assert state(mem, node_for(mem, "policy", POLICY)) == ("supported", "root", 0)
    mem.close()
