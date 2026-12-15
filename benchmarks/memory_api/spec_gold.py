"""标准答案的解析与校验。

答案文件只含评测端掌握的标准答案, 允许的字段比请求侧宽, 但仍然受白名单
约束, 以免题面与答案互相污染。
"""

from __future__ import annotations

from typing import Any

from benchmarks.memory_api.errors import MemoryApiGoldError
from benchmarks.memory_api.gold_models import (
    RELATIONS,
    CaseGold,
    ProbeGold,
    SideGold,
)
from benchmarks.memory_api.spec_requests import check_keys, require_mapping


def _parse_probe_gold(raw: Any, where: str) -> ProbeGold:
    """解析单个检索点的标准答案。"""
    payload = require_mapping(raw, where)
    allowed = frozenset(
        {
            "required",
            "optional",
            "limit_tokens",
            "forbidden_current",
            "forbidden_scoped",
            "forbidden_foreign",
            "allow_empty",
            "history_markers",
            "ambiguity_markers",
            "view",
        }
    )
    check_keys(payload, allowed, where, reject_answer_fields=False)
    required = payload.get("required", [])
    if not isinstance(required, list):
        raise MemoryApiGoldError(f"{where}.required must be a list")
    groups: list[tuple[str, ...]] = []
    for index, group in enumerate(required):
        if not isinstance(group, list) or not group:
            raise MemoryApiGoldError(f"{where}.required[{index}] must be a nonempty list")
        for item in group:
            if not isinstance(item, str) or not item.strip():
                raise MemoryApiGoldError(f"{where}.required[{index}] must contain nonempty text")
        groups.append(tuple(group))
    optional = payload.get("optional", [])
    if not isinstance(optional, list):
        raise MemoryApiGoldError(f"{where}.optional must be a list")
    optional_groups: list[tuple[str, ...]] = []
    for index, group in enumerate(optional):
        if not isinstance(group, list) or not group:
            raise MemoryApiGoldError(f"{where}.optional[{index}] must be a nonempty list")
        for item in group:
            if not isinstance(item, str) or not item.strip():
                raise MemoryApiGoldError(f"{where}.optional[{index}] must contain nonempty text")
        optional_groups.append(tuple(group))

    def _texts(key: str) -> tuple[str, ...]:
        raw_list = payload.get(key, [])
        if not isinstance(raw_list, list):
            raise MemoryApiGoldError(f"{where}.{key} must be a list")
        for item in raw_list:
            if not isinstance(item, str) or not item.strip():
                raise MemoryApiGoldError(f"{where}.{key} must contain nonempty text")
        return tuple(raw_list)

    allow_empty = payload.get("allow_empty", False)
    if not isinstance(allow_empty, bool):
        raise MemoryApiGoldError(f"{where}.allow_empty must be a boolean")
    view = payload.get("view", "current")
    if view not in ("current", "historical"):
        raise MemoryApiGoldError(f"{where}.view must be current or historical")
    return ProbeGold(
        required=tuple(groups),
        optional=tuple(optional_groups),
        limit_tokens=_texts("limit_tokens"),
        forbidden_current=_texts("forbidden_current"),
        forbidden_scoped=_texts("forbidden_scoped"),
        forbidden_foreign=_texts("forbidden_foreign"),
        allow_empty=allow_empty,
        history_markers=_texts("history_markers"),
        ambiguity_markers=_texts("ambiguity_markers"),
        view=view,
    )

def parse_side_gold(raw: Any, where: str) -> SideGold:
    """解析一侧的标准答案。"""
    payload = require_mapping(raw, where)
    probes = payload.get("probes")
    if not isinstance(probes, dict) or not probes:
        raise MemoryApiGoldError(f"{where}.probes must be a nonempty object")
    parsed = {
        str(probe_id): _parse_probe_gold(value, f"{where}.probes[{probe_id}]")
        for probe_id, value in probes.items()
    }
    return SideGold(probes=parsed)

def parse_case_gold(raw: Any, where: str) -> CaseGold:
    """解析一道题的标准答案。"""
    payload = require_mapping(raw, where)
    case_id = payload.get("case_id")
    if not isinstance(case_id, str) or not case_id.strip():
        raise MemoryApiGoldError(f"{where}.case_id must be nonempty text")
    relation = payload.get("relation")
    if relation not in RELATIONS:
        raise MemoryApiGoldError(f"{where}.relation must be one of {list(RELATIONS)}")
    left = parse_side_gold(payload.get("left"), f"{where}.left")
    right = parse_side_gold(payload.get("right"), f"{where}.right")
    return CaseGold(case_id=case_id, relation=relation, left=left, right=right)
