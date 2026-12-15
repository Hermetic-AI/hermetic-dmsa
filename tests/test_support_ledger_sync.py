"""账本驱动的增量同步: 每种变更来源都能单独追上, 工作量只与变更量及其下游有关.

同步报告里的 ``touched`` 是进入重算的节点数。下面每一条变更来源 (显式决定、事实状态
事件、新事实、状态行、属性陈述、切片信任、登记 / 撤销 / 直接改库的依赖组) 都各有一例:
做一次变更后同步, 受影响的只有它和它的下游, 索引与独立全量重算逐节点一致。最后用随机
操作序列把所有来源混在一起, 每一步都与全量重算比对。
"""

from __future__ import annotations

import random
from pathlib import Path

import pytest

from dmsa.memory.kernel.support_groups import revoke_group
from tests.ledger_sync_support import (
    APPROVAL,
    CANCELLATION,
    POLICY,
    Change,
    add_approval_group,
    cancel_policy,
    conclusion,
    evict_policy,
    graph,
    groups,
    move_alice,
    rename_team,
    reregister,
    restore_policy,
    revoke_paris_by_event,
    synced,
    withdraw_paris,
    world,
)
from tests.support_state_support import add, memory, node_for

# 每个来源一例: (名称, 操作, 应当进入重算的节点数)。种子都是一个事实或原文行, 下游只有
# 依赖它的那个结论 —— 两个节点。
CASES: list[tuple[str, Change, int]] = [
    ("decision", withdraw_paris, 2),
    ("fact-event", revoke_paris_by_event, 2),
    ("new-fact", move_alice, 2),
    ("status-line", cancel_policy, 2),
    ("property", rename_team, 2),
    ("chunk-trust", evict_policy, 2),
]


@pytest.mark.parametrize(("name", "change", "touched"), CASES)
def test_each_change_source_touches_only_itself_and_its_downstream(
    tmp_path: Path, name: str, change: Change, touched: int
) -> None:
    """正常路径: 一次变更之后, 只有变更的节点与它的下游进入重算."""
    mem = world(tmp_path / name)
    change(mem)

    report = synced(mem)

    assert (report["rebuilt"], report["seeds"], report["touched"]) == (False, 1, touched)
    assert report["changed"] > 0
    assert report["changed"] <= touched
    assert synced(mem)["touched"] == 0  # 追平之后再同步没有工作量
    mem.close()


def test_structure_changes_bring_nodes_in_and_out_of_the_graph(tmp_path: Path) -> None:
    """结构: 登记新组只重推导结论; 新前提进入图; 撤销后无人引用的前提离图."""
    mem = world(tmp_path / "a")
    size = len(graph(mem))

    reregister(mem)
    assert (synced(mem)["touched"], len(graph(mem))) == (1, size)

    add_approval_group(mem)
    report = synced(mem)
    assert (report["fresh"], report["touched"], report["graph_nodes"]) == (1, 2, size + 1)

    approval = node_for(mem, "approval", APPROVAL)
    revoke_group(mem.store.db, "u", next(g for g, members in groups(mem) if approval in members))
    mem.store.db.commit()
    # 撤销版本不高于上次同步的版本: 按「版本范围」查账查不到, 靠触发器记下的结构日志。
    report = synced(mem)

    assert (report["rebuilt"], report["gone"], report["touched"]) == (False, 1, 1)
    assert report["graph_nodes"] == size
    assert approval not in graph(mem)
    mem.close()


def test_direct_database_edits_are_caught(tmp_path: Path) -> None:
    """异常路径: 绕过登记入口直接改库 —— 改撤销版本走增量, 删整组退回整体重算, 结果一致."""
    mem = world(tmp_path / "a")
    db = mem.store.db
    reregister(mem)
    assert synced(mem)["touched"] == 1

    db.execute(
        "UPDATE support_groups SET revoked_rev=0 WHERE user_id='u' AND conclusion=?",
        (conclusion(mem),),
    )
    db.commit()
    assert synced(mem)["rebuilt"] is False

    removed = groups(mem)[0][0]
    db.execute("DELETE FROM support_members WHERE user_id='u' AND group_id=?", (removed,))
    db.execute("DELETE FROM support_groups WHERE user_id='u' AND group_id=?", (removed,))
    db.commit()
    assert synced(mem)["rebuilt"] is True
    assert synced(mem)["touched"] == 0
    mem.close()


def test_random_operations_match_the_full_recompute_at_every_step(tmp_path: Path) -> None:
    """属性测试: 随机混合全部变更来源 (含重启与撤销), 每一步索引都与独立全量重算一致."""
    rng = random.Random(1215)
    path = tmp_path / "a"
    mem = world(path)
    pool: list[Change] = [
        withdraw_paris,
        revoke_paris_by_event,
        move_alice,
        cancel_policy,
        rename_team,
        evict_policy,
        restore_policy,
        reregister,
        add_approval_group,
    ]
    for _ in range(120):
        if rng.random() < 0.15:
            mem.close()
            mem = memory(path, support_state=1)
            assert synced(mem)["touched"] == 0
        rng.choice(pool)(mem)
        registered = groups(mem)
        if rng.random() < 0.15 and registered:
            revoke_group(mem.store.db, "u", rng.choice(registered)[0])
            mem.store.db.commit()
        if rng.random() < 0.1 and (nodes := graph(mem)):
            action = rng.choice(("withdraw", "restore"))
            mem.decide_support("u", rng.choice(nodes), action, decided_by="r")
        report = synced(mem)
        assert (report["rebuilt"], report["overflow"]) == (False, False)
        assert report["touched"] <= len(graph(mem))
    mem.close()


def test_layout_from_earlier_code_is_upgraded_with_one_rebuild(tmp_path: Path) -> None:
    """边界: 库按更早的表结构建 (水位没有新列、条款没登记过), 打开后重扫并整体重算一次."""
    path = tmp_path / "a"
    mem = world(path)
    for column in ("trust_at", "node_count"):
        mem.store.db.execute(f"ALTER TABLE support_progress DROP COLUMN {column}")
    mem.store.db.execute("DELETE FROM support_provisions")
    mem.store.db.commit()
    mem.close()

    reopened = memory(path, support_state=1)
    add(reopened, "cancel", CANCELLATION)
    policy = node_for(reopened, "policy", POLICY)

    assert synced(reopened)["rebuilt"] is True  # 升级: 重扫补齐条款索引后整体重算
    assert synced(reopened)["touched"] == 0
    assert reopened.resolve_support("u", [policy])[policy].reason == "revoked"
    reopened.close()


def test_work_is_proportional_to_the_change_not_to_the_graph(tmp_path: Path) -> None:
    """成本: 10 层 × 30 宽的分层图里撤销一个叶子, 只有它所在的那一链进入重算."""
    width, depth = 30, 10
    mem = memory(tmp_path / "a", support_state=1)
    names = [[f"leaf {j:03d} statement." for j in range(width)]] + [
        [f"layer {i} conclusion {j:03d} holds." for j in range(width)] for i in range(1, depth + 1)
    ]
    add(mem, "nodes", "\n".join(line for layer in names for line in layer))
    layers = [[node_for(mem, "nodes", line) for line in layer] for layer in names]
    for level in range(1, depth + 1):
        below = layers[level - 1]
        for j in range(width):
            mem.register_support(
                "u", layers[level][j], [below[j], below[(j + 1) % width]], origin="explicit"
            )
    assert synced(mem)["graph_nodes"] == width * (depth + 1)

    mem.decide_support("u", layers[0][7], "withdraw", decided_by="auditor")
    report = synced(mem)

    chain = 1 + sum(range(2, depth + 2))  # 叶子, 加上每一层比下一层多一个的结论
    assert (report["rebuilt"], report["seeds"]) == (False, 1)
    assert report["touched"] == chain < report["graph_nodes"] // 4
    mem.close()
