"""账本驱动增量同步的测试共用部分: 一个有事实、条款、属性陈述的小世界, 与各种变更."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from dmsa.memory import CodingMemory
from dmsa.memory.adapters.fact_support import set_state
from dmsa.memory.coding.trust_store import now_seconds
from dmsa.memory.kernel.support_groups import ORIGIN_EXPLICIT
from dmsa.memory.kernel.support_nodes import Node
from dmsa.memory.kernel.support_progress_store import allocate_revision
from tests.support_state_support import add, memory, mid_of, node_for

PARIS, MOVED = "Alice lives in Paris.", "Alice moved to Berlin."
TRIP = "I am travelling to Berlin next week."
POLICY = "The employee policy allows business class for senior employees."
CONCLUSION = "I can book business class for this trip."
CITED = f"{CONCLUSION}\nThis is because {POLICY[:-1].lower()} and {TRIP[0].lower() + TRIP[1:-1]}."
NAME, RENAMED = "Our team is called Atlas.", "Our team is named Phoenix now."
PROJECT = "The Atlas project is approved."
APPROVAL = "The director approved business class for this trip."
CANCELLATION = "The employee policy was cancelled last week."
VISIT = "The Paris visit is confirmed."
Change = Callable[[CodingMemory], None]


def world(path: Path) -> CodingMemory:
    """事实、条款、属性陈述各一条, 三个结论分别靠显式引用依赖它们."""
    mem = memory(path, support_state=1)
    for request, text in (
        ("paris", PARIS),
        ("trip", TRIP),
        ("policy", POLICY),
        ("cite", CITED),
        ("name", NAME),
        ("project", f"{PROJECT}\nThis is because our team is called Atlas."),
        ("visit", f"{VISIT}\nThis is because {PARIS[:-1]}."),
    ):
        add(mem, request, text)
    assert mem.sync_support("u")["rebuilt"] is True
    return mem


def graph(mem: CodingMemory) -> list[str]:
    """索引里的全部节点 (同步之后就是图里的全部节点)."""
    rows = mem.store.db.execute("SELECT node FROM support_current WHERE user_id='u' ORDER BY node")
    return [str(row[0]) for row in rows]


def synced(mem: CodingMemory) -> dict[str, Any]:
    """同步一次, 并要求索引与独立全量重算逐节点一致、节点数账目相符."""
    report: dict[str, Any] = mem.sync_support("u")
    check = mem.verify_support_index("u")
    assert check["consistent"], check
    assert report["graph_nodes"] == len(graph(mem))
    return report


def groups(mem: CodingMemory) -> list[tuple[str, list[str]]]:
    """(组号, 前提) 列表."""
    db = mem.store.db
    found = []
    for row in db.execute("SELECT group_id FROM support_groups WHERE user_id='u'"):
        members = db.execute(
            "SELECT premise FROM support_members WHERE user_id='u' AND group_id=?", (row[0],)
        ).fetchall()
        found.append((str(row[0]), [str(member[0]) for member in members]))
    return found


def conclusion(mem: CodingMemory) -> str:
    """订票结论的节点 ID."""
    return node_for(mem, "cite", CONCLUSION)


def withdraw_paris(mem: CodingMemory) -> None:
    paris = Node.fact("u", mid_of(mem, "paris"), PARIS).id
    mem.decide_support("u", paris, "withdraw", decided_by="auditor")


def revoke_paris_by_event(mem: CodingMemory) -> None:
    revision = allocate_revision(mem.store.db, "u")
    set_state(mem.store.db, "u", mid_of(mem, "paris"), PARIS, "revoked", revision, "02")
    mem.store.db.commit()


def move_alice(mem: CodingMemory) -> None:
    add(mem, "moved", MOVED)


def cancel_policy(mem: CodingMemory) -> None:
    add(mem, "cancel", CANCELLATION)


def rename_team(mem: CodingMemory) -> None:
    add(mem, "renamed", RENAMED)


def set_trust(mem: CodingMemory, request: str, evicted: int) -> None:
    """按淘汰路径自己的写法改切片信任状态 (统计行的更新时刻是水位)."""
    chunk = mem.store.db.execute(
        "SELECT id FROM chunks WHERE user_id='u' AND request_id=?", (request,)
    ).fetchone()[0]
    moment = now_seconds()
    db = mem.store.db
    db.execute(
        "INSERT OR IGNORE INTO memory_stats(chunk_id,user_id,first_revision,created_at,updated_at)"
        " VALUES(?, 'u', 1, ?, ?)",
        (chunk, moment, moment),
    )
    db.execute(
        "UPDATE memory_stats SET evicted=?, updated_at=? WHERE user_id='u' AND chunk_id=?",
        (evicted, moment, chunk),
    )
    db.commit()


def evict_policy(mem: CodingMemory) -> None:
    set_trust(mem, "policy", 1)


def restore_policy(mem: CodingMemory) -> None:
    set_trust(mem, "policy", 0)


def reregister(mem: CodingMemory) -> None:
    mem.register_support(
        "u", conclusion(mem), [node_for(mem, "name", NAME)], origin=ORIGIN_EXPLICIT
    )


def add_approval_group(mem: CodingMemory) -> None:
    exists = mem.store.db.execute(
        "SELECT 1 FROM requests WHERE user_id='u' AND request_id='approval'"
    ).fetchone()
    if exists is None:
        add(mem, "approval", APPROVAL)
    mem.register_support(
        "u", conclusion(mem), [node_for(mem, "approval", APPROVAL)], origin=ORIGIN_EXPLICIT
    )
