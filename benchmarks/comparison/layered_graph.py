"""局部多层覆盖图。每个查询从授权历史重建，撤回不改变原始事件。"""

from __future__ import annotations

from collections import defaultdict
from decimal import Decimal, InvalidOperation
from graphlib import CycleError, TopologicalSorter
from itertools import combinations

from benchmarks.comparison.revision_graph import compatible
from dmsa.console.comparison.store import Json

Scope = frozenset[tuple[str, str, tuple[str, ...]]]


def layer_key(event: Json) -> Scope:
    """用条件内容标识分支，重复约束不增加层级。"""
    return frozenset(
        (
            t["key"],
            t["op"],
            tuple(
                v.removesuffix(t["unit"]).strip() if t["kind"] == "quantity" else v
                for v in t["operands"]
            ),
        )
        for t in event["terms"]
    )


def contains(parent: Scope, child: Scope) -> bool:
    """子条件必须满足父条件的每一维，支持嵌套日期区间和枚举子集。"""
    if parent == child:
        return False
    strict = len(child) > len(parent)
    for key, op, values in parent:
        if (key, op, values) in child:
            continue
        found = False
        for axis, child_op, other in child:
            if key != axis:
                continue
            if op == child_op == "between" and len(values) == len(other) == 2:
                found = values[0] <= other[0] <= other[1] <= values[1] and values != other
            elif op == "in" and child_op in ("eq", "in"):
                found = set(other) < set(values)
            elif op in ("ge", "gt", "le", "lt") and child_op in ("ge", "gt", "le", "lt"):
                if op[0] != child_op[0]:
                    continue
                try:
                    a, b = Decimal(values[0]), Decimal(other[0])
                    found = (b > a if op[0] == "g" else b < a) or (
                        a == b and op.endswith("e") and child_op.endswith("t")
                    )
                except InvalidOperation:
                    continue
            if found:
                break
        if not found:
            return False
        strict = True
    return strict


def links_for(slot: str, nodes: dict[int, Json], trace: Json) -> set[int] | None:
    """遵循原件顺序，按父条件子集继承；同级互斥分支不按时间互相吞并。"""
    layers: dict[Scope, list[int]] = defaultdict(list)
    for pos, e in sorted(nodes.items()):
        layers[layer_key(e)].append(pos)
    # 同字段既有加入又有按值撤回，且无版本恢复时，用成员集合解释逐个确认。
    ops = {row["op"] for row in nodes.values()}
    collection = {"add", "remove"} <= ops and "restore" not in ops
    if collection:
        trace.setdefault("collections", []).append(slot)
    paths: dict[Scope, dict[str, int]] = {}
    history: dict[Scope, dict[str, int]] = {}
    edges: list[Json] = []
    order: TopologicalSorter[Scope] = TopologicalSorter()
    for k in layers:
        order.add(k, *(p for p in layers if contains(p, k)))
    try:
        sequence = list(order.static_order())
    except CycleError:
        trace["conflicts"].append({"slot": slot, "reason": "cycle"})
        return None
    depths: dict[Scope, int] = {}
    for scope in sequence:
        subsets = [key for key in paths if contains(key, scope)]
        parents = [k for k in subsets if not any(contains(k, other) for other in subsets)]
        depths[scope] = max((depths[k] for k in parents), default=-1) + 1
        live: dict[str, int] = {}
        seen: dict[str, int] = {}
        for parent in parents:
            for value, pos in paths[parent].items():
                if value in live and live[value] != pos:
                    trace["conflicts"].append({"slot": slot, "reason": "ambiguous_parent"})
                    return None
                live[value] = pos
            seen.update(history[parent])
        for pos in layers[scope]:
            event = nodes[pos]
            op, value = event["op"], event["value"]
            if collection and op == "set":
                op = "add"
            if op == "remove":
                if value not in live or live[value] >= pos:
                    trace["conflicts"].append(
                        {"slot": slot, "reason": "missing_member", "origin": pos}
                    )
                    return None
                old = live.pop(value)
                edges.append({"old": old, "new": pos, "action": "remove", "depth": depths[scope]})
                continue
            if op == "restore":
                if value not in seen or seen[value] >= pos:
                    trace["conflicts"].append(
                        {"slot": slot, "reason": "unverified_restore", "origin": pos}
                    )
                    return None
                edges.append(
                    {"old": seen[value], "new": pos, "action": "restore", "depth": depths[scope]}
                )
            if op in ("set", "restore"):
                if len(live) > 1 and op == "set":
                    trace["conflicts"].append(
                        {"slot": slot, "reason": "set_after_collection", "origin": pos}
                    )
                    return None
                for prev in live.values():
                    edges.append(
                        {
                            "old": prev,
                            "new": pos,
                            "action": "override" if layer_key(nodes[prev]) != scope else "replace",
                            "depth": depths[scope],
                        }
                    )
                live.clear()
            elif op == "add":
                for prev in live.values():
                    edges.append({"old": prev, "new": pos, "action": "add", "depth": depths[scope]})
            else:
                return None
            live[value] = pos
            seen[value] = pos
        paths[scope] = live
        history[scope] = seen
    leaves = [k for k in paths if not any(contains(k, other) for other in paths)]
    if len(leaves) > 1 and any(paths[k] != paths[leaves[0]] for k in leaves):
        trace["conflicts"].append({"slot": slot, "reason": "incomparable_scopes"})
        return None
    trace["edges"].extend(edges)
    return {pos for leaf in leaves for pos in paths[leaf].values()}


def apply_layers(
    texts: dict[int, str], compiled: dict[int, Json], hidden: set[int], outside: set[int], log: Json
) -> set[int]:
    """独立处理每个字段，只有有效且维度可比较的事件能生成覆盖关系。"""
    trace: Json = {"edges": [], "conflicts": [], "active": {}}
    log["layers"] = trace
    groups: dict[str, dict[int, Json]] = defaultdict(dict)
    for pos, event in compiled.items():
        if pos not in outside:
            groups[event["slot"]][pos] = event
    for slot, nodes in groups.items():
        if len(nodes) < 2:
            continue
        if any(
            not compatible(texts[i], texts[j]) and layer_key(nodes[i]) == layer_key(nodes[j])
            for i, j in combinations(nodes, 2)
        ):
            trace["conflicts"].append({"slot": slot, "reason": "incompatible_scope"})
            hidden -= nodes.keys()
            continue
        types = {(n["kind"], n["unit"]) for n in nodes.values()}
        if len(types) > 1 or any(n["match"] is not True for n in nodes.values()):
            trace["conflicts"].append({"slot": slot, "reason": "unknown_or_type_conflict"})
            hidden -= nodes.keys()
            continue
        selected = links_for(slot, nodes, trace)
        if selected is None:
            hidden -= nodes.keys()
            continue
        if not selected:
            # 空集合需要保留最后的撤销凭据，不能复活已经移除的成员。
            selected = {max(nodes)}
        trace["active"][slot] = sorted(selected)
        hidden -= nodes.keys()
        hidden.update(nodes.keys() - selected)
    return hidden & texts.keys()
