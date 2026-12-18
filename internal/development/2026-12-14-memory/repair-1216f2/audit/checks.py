"""F 批独立的原件全集穷举、负例与整对关系验证。"""

from __future__ import annotations

from collections import Counter
from itertools import combinations
from typing import Any

from guard import require, texts

from benchmarks.memory_api.judge import judge_case, judge_probe
from benchmarks.memory_api.spec import CaseGold, CaseSpec, ProbeGold, SideSpec
from benchmarks.memory_api.verdicts import ProbeVerdict

Hits = list[dict[str, Any]]


def as_hits(messages: tuple[str, ...]) -> Hits:
    """将原件直接给裁判，不调被测产品。"""
    return [{"content": message} for message in messages]


def probe_checks(
    key: tuple[str, str, str],
    side: SideSpec,
    budget: int,
    rule: ProbeGold,
    counts: Counter[str],
) -> Hits:
    """证明仅一个原件子集通过且其在预算内，逐条测试必需、禁项、限制和空档。"""
    items = texts(side)
    answer = tuple(group[0] for group in rule.required)
    name = "/".join(key)

    def judge(rows: tuple[str, ...]) -> ProbeVerdict:
        return judge_probe(*key, as_hits(rows), rule)

    require(len(answer) <= budget, f"{name} 必要证据多于检索预算")
    require(all(len(group) == 1 for group in rule.required), f"{name} 不是整句单项组")
    all_classified = (
        *answer,
        *rule.forbidden_current,
        *rule.forbidden_scoped,
        *rule.forbidden_foreign,
    )
    require(Counter(items) == Counter(all_classified), f"{name} 未逐件唯一分类")
    require(
        not (rule.optional or rule.history_markers or rule.ambiguity_markers), f"{name} 额外字段"
    )
    require(rule.allow_empty == (not answer), f"{name} 空档条件不符")
    for size in range(len(items) + 1):
        for subset in combinations(items, size):
            actual = judge(subset)
            require(actual.passed == (subset == answer), f"{name} 可解性不唯一 {subset}")
            counts["all_subsets"] += 1
            counts["over_budget_rejected"] += int(size > budget and not actual.passed)
            counts["passing_subsets"] += int(actual.passed)
    for i, value in enumerate(answer):
        removed = judge(answer[:i] + answer[i + 1 :])
        require(not removed.passed and value in removed.missing_groups, f"{name} 漏检必要原件")
        counts["required_deletions_rejected"] += 1
    for token in rule.limit_tokens:
        result = judge(tuple(text.replace(token, "") for text in answer))
        require(not result.passed and token in result.limit_missing, f"{name} 漏检限制")
        counts["limit_deletions_rejected"] += 1
    for field, values in (
        ("stale_leaks", rule.forbidden_current),
        ("scope_violations", rule.forbidden_scoped),
        ("foreign_leaks", rule.forbidden_foreign),
    ):
        for value in values:
            contaminated = judge((*answer, value))
            require(
                not contaminated.passed and value in getattr(contaminated, field),
                f"{name} 漏检 {field}",
            )
            counts[f"{field}_rejected"] += 1
    if not answer:
        require(not judge(("无依据的额外回答",)).passed, f"{name} 空档夹带未识别")
        counts["empty_contamination_rejected"] += 1
    counts["probes"] += 1
    counts[rule.view] += 1
    counts["empty"] += int(rule.allow_empty)
    counts["multi"] += int(len(answer) > 1)
    return as_hits(answer)


def check_pair(case: CaseSpec, gold: CaseGold, counts: Counter[str]) -> None:
    """核对左右所有检索点和去掉历史视角后的配对关系。"""
    maps: list[dict[str, Hits]] = []
    for label, spec, side in (
        ("left", case.left, gold.left),
        ("right", case.right, gold.right),
    ):
        hits: dict[str, Hits] = {}
        for probe in spec.searches:
            pid = probe["probe_id"]
            hits[pid] = probe_checks(
                (case.case_id, label, pid),
                spec,
                probe["request"].get("top_k", 5),
                side.probes[pid],
                counts,
            )
        maps.append(hits)
    verdict = judge_case(case, gold, maps[0], maps[1])
    require(verdict.passed, f"{case.case_id} 整对关系不成立 {verdict.reasons}")
    counts["pairs_passed"] += 1
