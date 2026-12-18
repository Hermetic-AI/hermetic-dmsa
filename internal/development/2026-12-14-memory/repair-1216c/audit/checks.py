"""独立盲审使用的逐点正反例与整对关系校验。只喂评分器合成响应。"""

from __future__ import annotations

import hashlib
from collections import Counter
from pathlib import Path
from typing import Any

from benchmarks.memory_api.errors import MemoryApiCaseError
from benchmarks.memory_api.judge import ProbeVerdict, judge_case, judge_probe
from benchmarks.memory_api.spec import CaseGold, CaseSpec, ProbeGold, digest, match_gold

HERE = Path(__file__).resolve().parent
FROZEN = "cc79ef154f87355555307e0ef420ea34eaf228452e6d86fa77bec8026c66da9b"
CASES = HERE.parent / "fresh" / "cases.jsonl"
SEAL = HERE / "inference.json"
Rows = list[dict[str, Any]]


def sha(path: Path) -> str:
    """以原始字节计算摘要。"""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def sources() -> dict[str, str]:
    """保留所用正式解析器与裁判的摘要，便于复核版本。"""
    modules = (
        "spec",
        "spec_requests",
        "spec_gold",
        "gold_models",
        "judge",
        "markers",
        "relation",
        "verdicts",
        "errors",
    )
    base = Path("benchmarks") / "memory_api"
    actual = {name: sha(base / f"{name}.py") for name in modules}
    check(digest(actual) == FROZEN, "与独立运行方复核的冻结判分器不一致")
    return actual


def check(ok: bool, where: str) -> None:
    """即便优化模式下也拒绝没有通过的审查项。"""
    if not ok:
        raise MemoryApiCaseError(where)


def content(parts: list[str]) -> Rows:
    """把各个断言放进同一条返回，不依赖检索上限。"""
    return [{"content": "。".join(parts)}] if parts else []


def inspect_probe(case_id: str, side: str, pid: str, rule: ProbeGold, stats: Counter[str]) -> Rows:
    """对每个检索点逐组删除必需证据或限制，逐项加入禁值并核实判因。"""
    key = f"{case_id}/{side}/{pid}"

    def verdict(parts: list[str]) -> ProbeVerdict:
        """调用独立的正式逐点评分入口。"""
        return judge_probe(case_id, side, pid, content(parts), rule)

    values = [group[0] for group in rule.required]
    parts = values + list(rule.limit_tokens)
    check(rule.allow_empty == (not parts), f"{key} 空档标记")
    check(verdict(parts).passed, f"{key} 完整依据")
    stats["probes"] += 1
    stats[rule.view] += 1
    if parts:
        check(not verdict([]).passed, f"{key} 不应接受空数组")
        stats["nonempty"] += 1
    else:
        check(not verdict(["无证据"]).passed, f"{key} 空档只接受空数组")
        stats["empty_only"] += 1

    for i, group in enumerate(rule.required):
        alt = parts.copy()
        for value in group:
            alt[i] = value
            check(verdict(alt).passed, f"{key} 第 {i + 1} 组可判定性")
            stats["accepted_phrasings"] += 1
        missing = verdict(parts[:i] + parts[i + 1 :])
        check(
            missing.verdict == "fail" and missing.missing_groups == ("|".join(group),),
            f"{key} 第 {i + 1} 组缺失",
        )
        stats["missing_required"] += 1
    for i, token in enumerate(rule.limit_tokens, start=len(values)):
        missing = verdict(parts[:i] + parts[i + 1 :])
        check(
            missing.verdict == "fail" and missing.limit_missing == (token,),
            f"{key} 缺失限制条件",
        )
        stats["missing_limit"] += 1

    for kind, banned in (
        ("stale_leaks", rule.forbidden_current),
        ("scope_violations", rule.forbidden_scoped),
        ("foreign_leaks", rule.forbidden_foreign),
    ):
        for term in banned:
            bad = verdict([*parts, term])
            check(
                bad.verdict == "fail" and getattr(bad, kind) == (term,),
                f"{key} 夹带 {kind}",
            )
            stats[kind] += 1
            marked = verdict([*parts, f"[仅历史] {term}"])
            if kind == "stale_leaks":
                check(marked.passed == bool(parts), f"{key} 仅作历史说明的旧值")
            else:
                check(
                    not marked.passed and getattr(marked, kind) == (term,),
                    f"{key} 仅作历史说明的越界值",
                )
            stats["marked_bans"] += 1
    return content(parts)


def inspect_all(cases: list[CaseSpec], answers: dict[str, CaseGold]) -> dict[str, int]:
    """逐点检查后，还要确认两侧同时满足正式反事实关系。"""
    match_gold(cases, answers)
    count = Counter(c.family for c in cases)
    check(len(count) == 12 and set(count.values()) == {10}, "题族分布")
    stats: Counter[str] = Counter(families=len(count))
    for case in cases:
        entry = answers[case.case_id]
        results = []
        for name, side, inputs in (
            ("left", entry.left, case.left),
            ("right", entry.right, case.right),
        ):
            docs = [msg["content"] for item in inputs.adds for msg in item["messages"]]
            for pid, rule in side.probes.items():
                hits = [
                    {"content": d}
                    for d in docs
                    if any(term in d for group in rule.required for term in group)
                ]
                check(
                    judge_probe(case.case_id, name, pid, hits, rule).passed,
                    f"{case.case_id}/{name}/{pid} 原文可判定",
                )
                stats["source_checks"] += 1
            results.append(
                {
                    pid: inspect_probe(case.case_id, name, pid, rule, stats)
                    for pid, rule in side.probes.items()
                }
            )
        result = judge_case(case, entry, results[0], results[1])
        check(result.passed, f"{case.case_id} 整对关系")
        stats["pairs"] += 1
    return dict(stats)
