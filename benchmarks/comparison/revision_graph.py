"""以来源编号为节点验证修订图。边从被替换原件指向确认变更的原件。"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from graphlib import CycleError, TopologicalSorter

from benchmarks.comparison.condition_program import PENDING, compile_view, scope
from dmsa.console.comparison.store import Json


@dataclass(frozen=True)
class Edge:
    """回退也是一个新事件，不允许从新节点反向连回历史。"""

    old: int
    new: int
    action: str


def validate(nodes: set[int], edges: list[Edge]) -> str | None:
    """拒绝无来源、分叉、循环及逆时间变更。"""
    graph: TopologicalSorter[int] = TopologicalSorter()
    targets: dict[int, int] = {}
    for e in edges:
        if e.old not in nodes or e.new not in nodes:
            return "missing"
        if e.action not in ("replace", "rollback", "override"):
            return "invalid_action"
        if e.old in targets and targets[e.old] != e.new:
            return "fork"
        targets[e.old] = e.new
        graph.add(e.new, e.old)
    try:
        graph.prepare()
    except CycleError:
        return "cycle"
    if any(e.old >= e.new for e in edges):
        return "reverse"
    return None


def compatible(a: str, b: str) -> bool:
    """不同对象或显式范围互斥时禁止归并。"""
    left, right = scope(a), scope(b)
    return all(not left[k].isdisjoint(right[k]) for k in left.keys() & right.keys())


def restore_evidence(old: str, new: str) -> bool:
    """回退需要恢复语义和可追溯的共同值片段。"""
    if not re.search(r"恢复|回到|退回|切回|恢复为|重新|撤销|沿用", new):
        return False
    suffix = re.split(r"恢复|回到|退回|切回|重新采用|撤销|沿用", new)[-1].strip(" ，。")
    values = re.findall(r"[A-Za-z0-9]+(?:[.:∶-][A-Za-z0-9]+)*", suffix)
    if values:
        return any(
            re.search(r"(?<![A-Za-z0-9])" + re.escape(v) + r"(?![A-Za-z0-9])", old) for v in values
        )
    return len(suffix) >= 2 and suffix in old


def verified_view(
    query: str, texts: dict[int, str], day: str | None, audit: Json, log: Json, verify: bool
) -> set[int]:
    """在编译结果上核对边方向；不明关联保留，历史视图不删。"""
    hidden = compile_view(query, texts, day, audit, log)
    plan = log["program"]
    if not verify or plan["history"] or plan.get("conflict") or audit.get("status") != "ok":
        return hidden
    origins = sorted(texts)
    if audit["origins"] != origins or len(audit["items"]) != len(origins):
        return set()
    intent = audit["intent"]
    last = origins[-1]
    states = {p: item["state"] for p, item in zip(origins, audit["items"], strict=True)}
    outside = set(plan["outside"])
    protected = set(plan["protected"])
    edges: list[Edge] = []
    trace: Json = {"edges": [], "rejected": []}
    log["graph"] = trace
    # 不允许仅凭模型的 superseded 标记就丢弃原件。
    hidden -= {p for p, s in states.items() if s == "superseded" and p not in outside}
    for p in origins:
        if states[p] == "superseded" and p == last:
            trace["rejected"].append({"origin": p, "reason": "no_successor"})
    if intent in ("add", "independent", "proposal", "deny"):
        if intent in ("proposal", "deny") and PENDING.search(texts[last]) and last not in protected:
            hidden.add(last)
        return hidden if len(hidden) < len(texts) else set()
    if last in outside or last in protected or PENDING.search(texts[last]):
        return hidden
    if intent == "override" and last not in {
        c["origin"] for c in plan["clauses"] if c["match"] is True
    }:
        return hidden
    if intent not in ("replace", "rollback", "override"):
        return hidden
    eligible = [
        p
        for p in origins[:-1]
        if p not in outside | protected
        and states[p] not in ("unconfirmed", "outside", "unknown")
        and not PENDING.search(texts[p])
    ]
    if not eligible:
        return hidden
    if any(not compatible(texts[p], texts[last]) for p in eligible):
        trace["rejected"].append({"origin": last, "reason": "scope"})
        return hidden
    if intent == "rollback" and not any(restore_evidence(texts[p], texts[last]) for p in eligible):
        trace["rejected"].append({"origin": last, "reason": "no_restore"})
        return hidden
    if (
        len(eligible) > 1
        and intent != "rollback"
        and not all(states[p] == "superseded" for p in eligible[:-1])
    ):
        trace["rejected"].append({"origin": last, "reason": "ambiguous"})
        return hidden
    if states[last] in ("outside", "unknown", "unconfirmed"):
        return hidden
    if re.search(r"也可|同时保留|仍可|新增|并存|追加", texts[last]):
        return hidden
    edges = [Edge(p, last, intent) for p in eligible]
    reason = validate(set(texts), edges)
    if reason:
        trace["rejected"].append({"origin": last, "reason": reason})
        return hidden
    trace["edges"] = [asdict(e) for e in edges]
    return (hidden | set(eligible)) - {last}
