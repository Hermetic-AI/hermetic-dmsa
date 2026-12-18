"""用自造公开行验证状态、索引、快照和交付。"""

from pathlib import Path
from typing import Any

from dmsa.memory import CodingMemory, SearchPolicy, SourceMessage
from dmsa.memory.coding.ids import message_id
from dmsa.memory.coding.temporal import AsOf
from dmsa.memory.kernel.support_groups import ORIGIN_EXPLICIT
from dmsa.memory.kernel.support_nodes import Node
from dmsa.memory.kernel.support_rebuild import rebuild_support
from dmsa.memory.kernel.support_store import all_groups

USER = "probe"
QUERY = "青杉场馆活动通行"
ROWS = {
    "root": "青杉场馆活动通行需要审批。",
    "alt": "青杉场馆活动通行获得备用许可。",
    "tip": "青杉场馆活动通行凭证编号为Q712。",
}
NODES = {k: Node.line(USER, message_id(USER, k, 0), v).id for k, v in ROWS.items()}


def policy(level: int) -> SearchPolicy:
    """固定核心其余开关。"""
    return SearchPolicy(scope_revision=1, support_state=level)


def put(mem: CodingMemory, key: str, text: str) -> int:
    """调用真实 SDK 写入。"""
    return mem.add(key, USER, "s", [SourceMessage("user", text)])


def link(mem: CodingMemory, source: str) -> str:
    """新增一个独立的充分理由。"""
    return mem.register_support(USER, NODES["tip"], [NODES[source]], origin=ORIGIN_EXPLICIT)


def decide(mem: CodingMemory, key: str, action: str) -> None:
    """执行显式撤销或恢复。"""
    mem.decide_support(USER, NODES[key], action, decided_by="tester")


def compare(mem: CodingMemory, rev: int, expected: str | None) -> dict[str, Any]:
    """独立全图前向重算，对照读时求解的状态与完整依据。"""
    db = mem.store.db
    full = rebuild_support(db, USER, revision=rev)
    groups = {g.group_id: tuple(g.premises) for g in all_groups(db, USER, rev)}
    actual = mem.resolve_support(USER, full.keys(), known_rev=rev)
    mismatch = [
        node
        for node, (state, ids) in full.items()
        if node not in actual
        or actual[node].state != state
        or not actual[node].visible
        or sorted(actual[node].groups) != sorted(groups[i] for i in ids)
    ]
    answer = actual.get(NODES["tip"])
    state_name = answer.state.value if answer else None
    return {
        "revision": rev,
        "nodes": len(full),
        "state": state_name,
        "expected": expected,
        "mismatch": mismatch,
        "groups": len(answer.groups) if answer else 0,
        "ok": not mismatch and state_name == expected and (bool(full) == bool(expected)),
    }


def exercise(path: Path, level: int) -> list[dict[str, Any]]:
    """每档从新库开始，先真实检索再核验，绝不手动追平索引。"""
    mem = CodingMemory(path, policy=policy(level))
    records: list[dict[str, Any]] = []

    def check(label: str, expected: str | None, old: int | None = None) -> None:
        """记录当前索引以及指定的历史交付。"""
        rev = mem.store.revision(USER)
        if old is None:
            hits = tuple(mem.search(QUERY, USER, 5))
        else:
            hits = mem.temporal.search(QUERY, USER, 5, as_of=AsOf(revision=old)).hits
        index = mem.verify_support_index(USER) if level == 2 else None
        record = compare(mem, rev if old is None else old, expected)
        contents = [h.content for h in hits]
        has = any(ROWS["tip"] in text for text in contents)
        delivery = has == (expected == "supported") if level else None
        record.update(
            step=label, current=rev, index=index, hits=contents, delivered=has, delivery_ok=delivery
        )
        record["ok"] &= (index is None or index["consistent"]) and delivery is not False
        if expected is None:
            record["ok"] &= not contents
        records.append(record)

    try:
        check("empty", None)
        for key, text in ROWS.items():
            put(mem, key, text)
        link(mem, "root")
        initial = mem.store.revision(USER)
        check("initial", "supported")
        decide(mem, "root", "withdraw")
        withdrawn = mem.store.revision(USER)
        check("withdraw_root", "pending")
        check("look_back", "supported", initial)
        decide(mem, "root", "restore")
        check("restore", "supported")
        link(mem, "alt")
        check("same_revision_new_group", "supported")
        decide(mem, "root", "withdraw")
        check("alternate", "supported")
        decide(mem, "tip", "withdraw")
        check("direct", "withdrawn")
        mem.close()
        mem = CodingMemory(path, policy=policy(level))
        check("restart", "withdrawn")
        check("look_back_withdrawn", "pending", withdrawn)
        decide(mem, "tip", "restore")
        check("restore_tip", "supported")
        put(mem, "delay", "蓝色书架位于二层。")
        check("unrelated", "supported")
        db = mem.store.db
        db.execute(
            "UPDATE memory_stats SET evicted=1 WHERE user_id=? AND chunk_id IN "
            "(SELECT id FROM chunks WHERE user_id=? AND request_id='tip')",
            (USER, USER),
        )
        db.commit()
        hidden = mem.search(QUERY, USER, 5)
        records[-1]["evicted_visible"] = any(ROWS["tip"] in h.content for h in hidden)
        records[-1]["ok"] &= not records[-1]["evicted_visible"]
        if level == 2:
            review = mem.verify_support_index(USER)
            records[-1]["post_evict_index"] = review
            records[-1]["ok"] &= review["consistent"]
        previous = mem.store.revision(USER)
        mem.delete_scope(USER)
        mem.close()
        mem = CodingMemory(path, policy=policy(level))
        check("cleared", None)
        old_graph = rebuild_support(mem.store.db, USER, revision=previous)
        old_hits = mem.temporal.search(QUERY, USER, 5, as_of=AsOf(revision=previous)).hits
        new = put(mem, "tip", "蓝色书架存放画册。")
        check("reuse", None)
        old_hits += mem.temporal.search(QUERY, USER, 5, as_of=AsOf(revision=previous)).hits
        records[-1].update(old_nodes=len(old_graph), old_hits=len(old_hits), before_clear=previous)
        records[-1]["ok"] &= not old_graph and not old_hits and new > previous
        return records
    finally:
        mem.close()
