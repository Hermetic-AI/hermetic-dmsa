"""F 批独立盲核封存，只接受经确认的题面摘要，不加载作者金标。"""

from __future__ import annotations

import json
import sys
from collections import Counter
from collections.abc import Callable
from dataclasses import asdict
from datetime import datetime, timezone
from typing import Any

from checks import check_pair
from guard import (
    AUDIT,
    CASES,
    ENGINE_HASH,
    RUBRIC_HASH,
    checked_cases,
    engine_sources,
    require,
    sha,
)
from transcribe import Choice, transcribe

from benchmarks.memory_api.spec import (
    CaseGold,
    CaseSpec,
    SideGold,
    digest,
    match_gold,
    parse_case_gold,
)

SEAL = AUDIT / "independent_seal.json"
Select = Callable[[CaseSpec, str, int], Choice]


def solve(case: CaseSpec, select: Select) -> tuple[CaseGold, dict[str, Any]]:
    """先按题面选择消息，再统一转写为可交给通用判分器的结构。"""
    decisions: dict[str, Any] = {}
    answers: list[SideGold] = []
    for name, spec in (("left", case.left), ("right", case.right)):
        rules = {}
        decisions[name] = {}
        for i, probe in enumerate(spec.searches):
            pid = probe["probe_id"]
            choice = select(case, name, i)
            rules[pid], decisions[name][pid] = transcribe(spec, probe["request"], choice)
        answers.append(SideGold(rules))
    answer = CaseGold(case.case_id, case.relation, answers[0], answers[1])
    return answer, decisions


def prepare(expected: str, select: Select) -> dict[str, Any]:
    """核对标注规范、裁判和题面摘要，再复核独立选择与可解性。"""
    engine = engine_sources()
    cases, changes = checked_cases(expected)
    inferred = []
    parsed = {}
    reasons = {}
    counts: Counter[str] = Counter()
    for case in cases:
        own, reasoning = solve(case, select)
        entry = json.loads(json.dumps(asdict(own), ensure_ascii=False))
        restored = parse_case_gold(entry, case.case_id)
        require(own == restored, f"{case.case_id} 标注解析前后不符")
        check_pair(case, restored, counts)
        inferred.append(entry)
        parsed[case.case_id] = restored
        reasons[case.case_id] = reasoning
    match_gold(cases, parsed)
    require(counts["historical"] >= 40, "历史点少于 40")
    require(counts["empty"] >= 30, "空档少于 30")
    require(counts["multi"] >= 40, "多原件点少于 40")
    require(counts["passing_subsets"] == counts["probes"], "未满足原件组合唯一性")
    require(counts["pairs_passed"] == 120, "未完成全部配对核对")
    require(sha(CASES) == expected and engine_sources() == engine, "封存前输入改变")
    code = {file.name: sha(file) for file in sorted(AUDIT.glob("*.py"))}
    return {
        "batch": "F",
        "official_score": None,
        "cases_sha256": expected,
        "rubric_sha256": RUBRIC_HASH,
        "engine_sha256": ENGINE_HASH,
        "engine_files_sha256": engine,
        "independent_code_sha256": code,
        "independent_code_digest": digest(code),
        "inference_sha256": digest(inferred),
        "single_change_paths": changes,
        "families": dict(Counter(case.family for case in cases)),
        "checks": dict(counts),
        "inferred": inferred,
        "reasoning": reasons,
        "method": "只读题面依规范独立选取必要原件，按用户、仓库、版本、状态分类。"
        "对每点穷举所有原件子集并核对预算并测试逐条删除、混入禁项、限制缺失及空档。"
        "未使用作者答案、出题程序、产品或回放结果。",
        "scope": "通用裁判检查不区分大小写的整句包含。"
        "通过不足以说明无额外片段、重复、重排或大小写差异，严格原件核查需单列。",
    }


def freeze(expected: str, select: Select) -> str:
    """用独占创建保护原始封存记录。"""
    require(not SEAL.exists(), "独立封存记录已存在")
    payload = prepare(expected, select)
    payload["sealed_utc"] = datetime.now(timezone.utc).isoformat()
    payload["result_sha256"] = digest(payload)
    with SEAL.open("x", encoding="utf-8", newline="\n") as out:
        out.write(json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=2) + "\n")
    return sha(SEAL)


if __name__ == "__main__":
    from decisions import select

    freeze(sys.argv[1], select)
