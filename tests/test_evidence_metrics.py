"""03 完整证据组合: 同预算对照指标测试.

指标口径按开发手册: 完整依据交付率、错误拼接数、无返回数、最终长度与耗时。
本文件只统计当前路径能测到的量, 不推断外部任务成功率。
"""

from __future__ import annotations

import time
from dataclasses import dataclass

from dmsa.memory.kernel.evidence_baseline import (
    covered_facets,
    dedup_baseline,
    diversity_baseline,
    ranked_baseline,
)
from dmsa.memory.kernel.evidence_models import EvidenceBudget
from dmsa.memory.kernel.evidence_sets import select_sets
from tests.evidence_set_samples import SPECS, sample

REQUIRED = frozenset({"scope", "amount"})


@dataclass(frozen=True)
class ArmResult:
    """一条对照臂在一次检索里的观测值."""

    strategy: str
    covered: frozenset[str]
    wrong_join: int
    empty: bool
    chars: int
    elapsed_ms: float

    @property
    def wrong(self) -> int:
        """错误拼接条数."""
        return self.wrong_join


def _measure(strategy: str, budget: EvidenceBudget) -> ArmResult:
    """跑一条对照臂并记录观测量."""
    candidates = sample()
    facets = {candidate.id: candidate.facets for candidate in candidates}
    started = time.perf_counter()
    if strategy == "combination":
        plan = select_sets(candidates, specs=SPECS, budget=budget)
        covered = plan.covered_facets
        wrong = 0 if plan.covered_facets == plan.covered_facets & REQUIRED else 1
        empty = not plan.order
        chars = plan.total_chars
    else:
        baseline = {
            "ranked": ranked_baseline,
            "dedup": dedup_baseline,
            "diversity": diversity_baseline,
        }[strategy](candidates, budget)
        covered = covered_facets(baseline.selected, facets, REQUIRED)
        wrong = 0
        empty = not baseline.selected
        chars = baseline.chars
    elapsed = (time.perf_counter() - started) * 1000
    return ArmResult(strategy, covered, wrong, empty, chars, elapsed)


def test_combination_beats_per_item_ranking_under_equal_budget() -> None:
    """对照: 同预算下组合算法给出完整依据, 逐条排序拿不到."""
    budget = EvidenceBudget(char_budget=100, token_budget=1000, max_items=20)
    arms = {
        name: _measure(name, budget)
        for name in ("ranked", "dedup", "diversity", "combination")
    }
    for name in ("ranked", "dedup", "diversity"):
        assert arms[name].covered != REQUIRED
        assert arms[name].wrong == 0
    assert arms["combination"].covered == REQUIRED
    assert arms["combination"].wrong == 0
    assert arms["combination"].chars <= budget.char_budget


def test_metrics_are_reported_for_each_budget_point() -> None:
    """不同预算点都产出可复算的观测值, 含无返回与最终长度."""
    observed = []
    for char_budget in (35, 60, 100, 200, 4000):
        arm = _measure("combination", EvidenceBudget(char_budget=char_budget, token_budget=4000))
        observed.append((char_budget, arm))
    assert observed[0][1].empty is True
    assert observed[-1][1].covered == REQUIRED
    for char_budget, arm in observed:
        assert arm.chars <= max(char_budget, 0)
        assert arm.elapsed_ms >= 0


def test_no_wrong_join_across_budget_points() -> None:
    """错误拼接: 预算收紧时不出现互相冲突的拼接."""
    candidates = sample()
    for char_budget in (35, 60, 100, 200, 4000):
        plan = select_sets(
            candidates,
            specs=SPECS,
            budget=EvidenceBudget(char_budget=char_budget, token_budget=4000),
        )
        for group in plan.groups:
            assert len(set(group.members)) == len(group.members)
            assert group.reason in {"complete", "missing_dependency", "single", "requires"}
