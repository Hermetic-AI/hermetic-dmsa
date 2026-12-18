"""在授权范围内扩展候选。"""

from collections.abc import Container

from dmsa.memory.coding.models import SearchPolicy
from dmsa.memory.coding.storage import CodingStore
from dmsa.memory.coding.temporal import AsOf

EXPANSION_DISCOUNT = 0.5
RELATION_DISCOUNT = 0.6
EXPANSION_EPSILON = 1e-9


def _discount(base: float, factor: float) -> float:
    """保证扩展证据严格低于父命中，包括负分。"""
    return min(base * factor, base - EXPANSION_EPSILON)


def _expand(
    store: CodingStore,
    user_id: str,
    ordered: list[str],
    ranks: dict[str, float],
    policy: SearchPolicy,
    as_of: AsOf | None = None,
    allowed_ids: Container[str] | None = None,
) -> list[str]:
    """按同消息邻居与时间窗口内的关系扩展候选。"""
    expanded = list(ordered)
    seen = set(expanded)
    for cid in ordered:
        for neighbor in store.neighbors(user_id, cid, policy.neighbor_window):
            neighbor_id = str(neighbor["id"])
            if neighbor_id not in seen and (allowed_ids is None or neighbor_id in allowed_ids):
                seen.add(neighbor_id)
                ranks[neighbor_id] = _discount(ranks[cid], EXPANSION_DISCOUNT)
                expanded.append(neighbor_id)
    if policy.relation_window:
        for cid in list(expanded)[: policy.relation_window]:
            for related in store.relation_neighbors(user_id, cid, policy.relation_window, as_of):
                if related not in seen and (allowed_ids is None or related in allowed_ids):
                    seen.add(related)
                    ranks[related] = _discount(ranks[cid], RELATION_DISCOUNT)
                    expanded.append(related)
    return expanded
