"""只读复现 cycle2 冻结快照的 observations.condition_notes, 记录首个卡点。

快照版本没有 observation_sources 表, 直接扫 24 个种子的 tool/user 行;
若库里有该表说明读取端已不是快照版本, 只报告而不复现, 避免诊断错对象。
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any


def trace_conditions(
    store: Any, scope: str, ranks: dict[str, float], as_of: Any
) -> dict[str, Any]:
    """逐门复现条件观测配对, 返回真实计数与首个卡点。"""
    from dmsa.memory.coding.trust_store import evicted_ids
    from dmsa.memory.kernel import observations as obs

    info: dict[str, Any] = {"variant": "cycle2_snapshot"}
    if store.db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='observation_sources'"
    ).fetchone():
        info["variant"] = "not_snapshot"
        info["first_failed_gate"] = "not_replicated"
        return info
    seeds = sorted(ranks, key=lambda cid: (-ranks[cid], cid))[:24]
    blocked = evicted_ids(store.db, scope, tuple(seeds))
    groups: dict[tuple[str, str], list[tuple[str, Any]]] = defaultdict(list)
    n_rows = 0
    n_role_rows = 0
    n_lines = 0
    n_parsed = 0
    for row in store.rows_by_ids(scope, tuple(seeds), as_of):
        n_rows += 1
        cid = str(row["id"])
        if cid in blocked or row["role"] not in ("tool", "user"):
            continue
        n_role_rows += 1
        for line in str(row["text"]).splitlines():
            n_lines += 1
            for item in obs.parse_observations(line):
                n_parsed += 1
                groups[(str(row["session_id"]), item.metric)].append((cid, item))
    info.update(
        n_seeds=len(seeds),
        n_seed_rows=n_rows,
        n_tool_or_user_rows=n_role_rows,
        n_lines_scanned=n_lines,
        n_observations_parsed=n_parsed,
        n_groups=len(groups),
    )
    if not groups:
        info["first_failed_gate"] = "no_parsed_observation"
        return info
    accepted = 0
    rejected_state = 0
    rejected_pair = 0
    for members in groups.values():
        states: dict[tuple[tuple[str, str], ...], set[bool]] = defaultdict(set)
        for _cid, item in members:
            states[item.conditions].add(item.passed)
        for _cid, item in members:
            left = dict(item.conditions)
            if len(states[item.conditions]) != 1:
                rejected_state += 1
                continue
            hit = False
            for _rival, other in members:
                right = dict(other.conditions)
                if (
                    item.passed == other.passed
                    or len(states[other.conditions]) != 1
                    or left.keys() != right.keys()
                    or sum(left[k] != right[k] for k in left) != 1
                ):
                    continue
                hit = True
                break
            if hit:
                accepted += 1
            else:
                rejected_pair += 1
    info.update(
        n_accepted_pairs=accepted,
        n_rejected_by_ambiguous_state=rejected_state,
        n_rejected_by_no_single_condition_pair=rejected_pair,
    )
    info["first_failed_gate"] = "none" if accepted else "no_single_condition_pair"
    return info
