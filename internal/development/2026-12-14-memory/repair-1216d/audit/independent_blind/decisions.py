"""独立 D 轮答案汇总与题面单变量核验。"""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from families_entities import infer_entity
from families_scope import infer_scope
from families_temporal import infer_temporal
from helpers import changed_paths, need

from benchmarks.memory_api.errors import MemoryApiCaseError
from benchmarks.memory_api.gold_models import CaseGold, ProbeGold, SideGold
from benchmarks.memory_api.spec import CaseSpec, SideSpec


def infer_probe(
    case: CaseSpec, side: SideSpec, request: dict[str, Any]
) -> tuple[ProbeGold, list[str], str]:
    """依顺序查询相互独立的家族判读器。"""
    for infer_family in (infer_temporal, infer_scope, infer_entity):
        result = infer_family(case, side, request)
        if result is not None:
            return result
    raise MemoryApiCaseError(f"未知题族 {case.family}")


def infer_case(
    case: CaseSpec,
) -> tuple[CaseGold, dict[str, dict[str, list[str]]], dict[str, str]]:
    """推导题目左右答案、原文证据及简短判读依据。"""
    diff = changed_paths(asdict(case.left), asdict(case.right))
    need(len(diff) == 1, f"{case.case_id} 有 {len(diff)} 个变动字段：{diff}")
    sides: list[SideGold] = []
    evidence: dict[str, dict[str, list[str]]] = {}
    basis: dict[str, str] = {}
    for name, side in (("left", case.left), ("right", case.right)):
        probes: dict[str, ProbeGold] = {}
        evidence[name] = {}
        for search in side.searches:
            pid = search["probe_id"]
            rule, selected, why = infer_probe(case, side, search["request"])
            probes[pid] = rule
            evidence[name][pid] = selected
            basis[f"{name}/{pid}"] = why
        sides.append(SideGold(probes))
    return CaseGold(case.case_id, case.relation, sides[0], sides[1]), evidence, basis
