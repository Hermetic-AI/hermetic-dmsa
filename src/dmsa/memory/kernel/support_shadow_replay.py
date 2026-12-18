"""影子回放的副本部分: 在临时副本里登记候选组、按脚本回放, 并与独立全量构图对照.

只读正式库 (在线备份到临时文件), 所有登记、撤销与同步都发生在副本上。两个副本对照 ——
一个登记了提案的候选组, 一个没有 —— 得出提案波及的节点、多算的节点与回看历史的差异;
副本里的增量结果再与独立全量构图逐节点比对。打分 (:func:`score`) 用的真值由测试端
给出, 不进入供给器、校验与回放。
"""

from __future__ import annotations

import json
import sqlite3
import tempfile
from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any

from dmsa.memory.kernel.support_groups import ORIGIN_EXPLICIT, register_group
from dmsa.memory.kernel.support_nodes import SupportError
from dmsa.memory.kernel.support_progress_store import allocate_revision, decide
from dmsa.memory.kernel.support_propagate import sync_support
from dmsa.memory.kernel.support_proposal import Proposal
from dmsa.memory.kernel.support_rebuild import rebuild_support
from dmsa.memory.kernel.support_state import SupportContext, resolve_support
from dmsa.memory.kernel.support_store import history_floor, scope_revision
from dmsa.memory.kernel.support_verify import verify_index

if TYPE_CHECKING:
    from dmsa.memory.kernel.support_shadow import Task

# 影子回放里把哪几种状态算作「仍作现状交付」(与闸门同一口径: 争议带说明一起交付)。
DELIVERED = ("supported", "disputed")


def _states(db: sqlite3.Connection, scope: str, task: Task) -> dict[str, str]:
    """副本里每个图节点的索引状态, 外加任务涉及的节点 (不在图里的按读取路径判定).

    两个副本的图不一样 (一个多了候选组), 只比索引会让只在一边出现的节点无从比较;
    任务涉及的节点两边都给出状态, 比较才是「同一时点跨路径」的。
    """
    rows = db.execute("SELECT node,state FROM support_current WHERE user_id=?", (scope,)).fetchall()
    found = {str(row[0]): str(row[1]) for row in rows}
    context = SupportContext(scope, valid_at=task.day)
    missing = [node for node in task.mapping.values() if node not in found]
    for node, verdict in resolve_support(db, context, missing).items():
        found[node] = verdict.state.value
    return found


def _verdicts(result: Mapping[str, tuple[Any, ...]]) -> dict[str, str]:
    return {node: state.value for node, (state, _done) in result.items()}


def replay_copy(
    store: Any, task: Task, proposal: Proposal | None, *, pinned: bool = False
) -> dict[str, Any]:
    """在临时副本里登记候选组 (如有) 并按脚本回放; 返回各步状态、触达与对照差异.

    候选组自任务版本起可见, 不倒填: 回看更早的版本时它不存在。
    """
    with tempfile.TemporaryDirectory() as folder:
        copy = sqlite3.connect(Path(folder) / "shadow.sqlite")
        copy.row_factory = sqlite3.Row
        with store.lock:
            store.db.backup(copy)  # 在线备份: 对正式库只读
        try:
            scope = task.scope
            if pinned and scope_revision(copy, scope) != task.revision:
                raise SupportError("stale snapshot")
            if proposal is not None:
                _register(copy, task, proposal)
            sync_support(copy, scope, day=task.day)
            lookback = [
                _verdicts(rebuild_support(copy, scope, revision=earlier, day=task.day))
                for earlier in range(history_floor(copy, scope), task.revision)
            ]
            states, touched = [], 0
            for step in task.script:
                for member in step:
                    decide(
                        copy,
                        task.mapping[member],
                        "withdraw",
                        revision=allocate_revision(copy, scope),
                        decided_by="shadow",
                    )
                touched += sync_support(copy, scope, day=task.day).touched
                states.append(_states(copy, scope, task))
            check = verify_index(copy, scope, day=task.day)
            drift = len(check["mismatched"]) + len(check["missing"]) + len(check["extra"])
            drift += int(check["stale_snapshot"])
            return {"states": states, "touched": touched, "lookback": lookback, "drift": drift}
        finally:
            copy.close()


def _register(copy: sqlite3.Connection, task: Task, proposal: Proposal) -> None:
    """把提案的候选组登记进副本 (只在副本): 声明了同根的对按原件登记来源根."""
    known = task.source.ids
    roots: dict[str, str] = {}
    for left, right in proposal.same_root_pairs:
        # 文字更短、被另一方包含的是原件 (与校验器同一口径)。
        root, restated = sorted((left, right), key=lambda ident: len(known[ident]))
        roots[restated] = root
    for group in proposal.groups:
        register_group(
            copy,
            task.scope,
            task.mapping[proposal.conclusion_id],
            [task.mapping[member] for member in group],
            origin=ORIGIN_EXPLICIT,
            root=[task.mapping[roots.get(member, member)] for member in group],
            known_rev=task.revision,
        )


def compare(store: Any, task: Task, proposal: Proposal) -> dict[str, Any]:
    """有提案与没有提案的两个副本对照: 波及的节点、多算的节点、回看历史的差异."""
    baseline = replay_copy(store, task, None, pinned=True)
    shadow = replay_copy(store, task, proposal, pinned=True)
    labels = {node: label for label, node in task.mapping.items()}
    pairs = list(zip(baseline["states"], shadow["states"], strict=True))
    nodes = sorted(set().union(*(set(before) for before, _ in pairs)))
    impact = sorted(
        labels.get(node, node)
        for node in nodes
        if any(before.get(node) != mine.get(node) for before, mine in pairs)
    )
    history = sum(
        1
        for before, after in zip(baseline["lookback"], shadow["lookback"], strict=True)
        for node in before.keys() | after.keys()
        if before.get(node) != after.get(node)
    )
    conclusion = task.mapping[task.source.conclusion.id]
    return {
        "impact": impact,
        "drift": baseline["drift"] + shadow["drift"],
        "extra_touched": shadow["touched"] - baseline["touched"],
        "history_diff": history,
        "conclusion": [mine.get(conclusion) for _, mine in pairs],
    }


def score(report: Mapping[str, Any], truth: Mapping[str, Any]) -> dict[str, Any]:
    """按测试端的真值给一份影子报告打分 (真值不进入供给器、校验与回放).

    ``truth`` 给出每一步结论是否仍应交付 (``supported``) 与应当波及的临时编号
    (``impact``)。误停: 应交付却停了; 漏停: 应停下却仍交付。
    """
    supported = truth["supported"]
    delivered = [state in DELIVERED for state in report.get("conclusion", [])]
    pairs = list(zip(supported, delivered, strict=True))
    impact, wanted = set(report.get("impact", ())), set(truth["impact"])
    return {
        "false_stops": sum(1 for ok, now in pairs if ok and not now),
        "missed_stops": sum(1 for ok, now in pairs if not ok and now),
        "precision": len(impact & wanted) / len(impact) if impact else None,
        "recall": len(impact & wanted) / len(wanted) if wanted else None,
    }


__all__ = ["DELIVERED", "compare", "replay_copy", "score"]


def shadow_records(db: sqlite3.Connection, scope: str) -> list[dict[str, Any]]:
    """按版本返回影子记录 (只读入口, 交给评测与运维看拟变更与拒绝原因)."""
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='support_shadow'").fetchone():
        return []
    return [
        {
            "task_id": str(row["task_id"]),
            "revision": int(row["revision"]),
            "action": str(row["action"]),
            "reason": str(row["reason"]),
            "call_ms": float(row["call_ms"]),
            "model": str(row["model"]),
            "prompt_version": str(row["prompt_version"]),
            "report": json.loads(str(row["report"])),
        }
        for row in db.execute(
            "SELECT * FROM support_shadow WHERE user_id=? ORDER BY revision, task_id", (scope,)
        ).fetchall()
    ]
