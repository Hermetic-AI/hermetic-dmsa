"""03 完整证据组合: 选取行为测试."""

from __future__ import annotations

import dataclasses
import time

import pytest

from dmsa.memory.kernel.evidence_exact import exhaustive_reference
from dmsa.memory.kernel.evidence_models import (
    EvidenceBudget,
    EvidenceSetError,
    FacetSpec,
)
from dmsa.memory.kernel.evidence_sets import select_sets
from tests.evidence_set_samples import (
    FULL_MESSAGE,
    SPECS,
    build,
    sample,
)

BIG = EvidenceBudget(char_budget=4000, token_budget=2000, max_items=20)


def _reasons(plan: object) -> dict[str, str]:
    """把排除记录整理成候选 ID 到原因."""
    return {item.candidate_id: item.reason for item in plan.exclusions}  # type: ignore[attr-defined]


def test_single_candidate_answers_whole_query() -> None:
    """正常路径: 单条原文写全地点与金额时不必凑满组合."""
    candidates = build((FULL_MESSAGE,))
    plan = select_sets(candidates, specs=SPECS, budget=BIG)
    assert plan.order == ("F",)
    assert plan.covered_facets == frozenset({"scope", "amount"})
    assert plan.missing_facets == frozenset()
    assert plan.annotation == ""


def test_complementary_pair_beats_three_repeated_general_rules() -> None:
    """核心路径: 三条高相关复述挤不掉"适用关系 + 金额"这一组."""
    plan = select_sets(sample(), specs=SPECS, budget=BIG)
    assert plan.order == ("D", "E")
    assert plan.covered_facets == frozenset({"scope", "amount"})
    assert "500" not in plan.rendered
    assert _reasons(plan)["A"] == "not_selected"


def test_group_requires_explicit_reference() -> None:
    """依赖只由明确引用建立, 同名条款不会自动接成同一版本."""
    plan = select_sets(sample(), specs=SPECS, budget=BIG)
    assert [group.key for group in plan.groups] == ["D+E"]
    assert plan.groups[0].complete is True


def test_missing_dependency_keeps_only_bounded_partial() -> None:
    """必要依赖缺失: 只交付带边界说明的部分依据, 且不计入覆盖."""
    hidden = [
        dataclasses.replace(candidate, visible=False) if candidate.id == "E" else candidate
        for candidate in sample()
    ]
    plan = select_sets(hidden, specs=SPECS, budget=BIG)
    assert plan.order == ("D",)
    assert plan.covered_facets == frozenset()
    assert plan.missing_facets == frozenset({"scope", "amount"})
    assert plan.degraded[0].candidate_id == "D"
    assert plan.degraded[0].missing == ("E",)
    assert "缺少同批必要前提: E" in plan.rendered
    assert _reasons(plan)["E"] == "invisible"


def test_invisible_and_inactive_candidates_are_filtered() -> None:
    """失效证据和不可见证据不进候选."""
    candidates = [
        dataclasses.replace(candidate, active=False) if candidate.id == "A" else candidate
        for candidate in sample()
    ]
    candidates = [
        dataclasses.replace(candidate, visible=False) if candidate.id == "B" else candidate
        for candidate in candidates
    ]
    plan = select_sets(candidates, specs=SPECS, budget=BIG)
    reasons = _reasons(plan)
    assert reasons["A"] == "inactive"
    assert reasons["B"] == "invisible"


def test_candidates_from_other_period_are_excluded() -> None:
    """跨生效期: 给定时点之外的候选不进正文."""
    dated = [
        dataclasses.replace(candidate, valid_from=1700000000, valid_to=1800000000)
        for candidate in sample()
    ]
    plan = select_sets(dated, specs=SPECS, budget=BIG, valid_at=1600000000)
    reasons = _reasons(plan)
    assert set(reasons.values()) == {"not_valid_at"}


def test_conflicting_candidates_are_never_grouped() -> None:
    """版本冲突的两条不会拼成一个结论."""
    old = dataclasses.replace(
        sample()[4], id="E0", revision="2023", text="乙表：国内出差住宿费上限 600 元。"
    )
    new = dataclasses.replace(
        sample()[4], id="E1", revision="2024", text="乙表：国内出差住宿费上限 650 元。"
    )
    plan = select_sets([old, new], specs=SPECS, budget=BIG)
    assert len(plan.order) == 1
    assert plan.order[0] in {"E0", "E1"}


@pytest.mark.parametrize("items", [1, 2, 3])
def test_top_k_limits_delivered_evidence(items: int) -> None:
    """不同条数上限下交付的条数不超过上限."""
    budget = EvidenceBudget(char_budget=4000, token_budget=2000, max_items=items)
    plan = select_sets(sample(), specs=SPECS, budget=budget)
    assert len(plan.order) <= items


def test_exact_budget_fits_and_one_char_short_degrades() -> None:
    """刚好装得下时交付完整组, 差一个字符时降级为带边界的部分依据."""
    full = select_sets(sample(), specs=SPECS, budget=BIG)
    exact = EvidenceBudget(
        char_budget=full.total_chars, token_budget=full.total_tokens, max_items=20
    )
    assert select_sets(sample(), specs=SPECS, budget=exact).order == ("D", "E")
    short = EvidenceBudget(
        char_budget=full.total_chars - 1, token_budget=full.total_tokens, max_items=20
    )
    degraded = select_sets(sample(), specs=SPECS, budget=short)
    assert degraded.order != ("D", "E")
    assert degraded.covered_facets != frozenset({"scope", "amount"})


def test_no_return_when_budget_cannot_hold_bounded_evidence() -> None:
    """预算不足: 连带边界的部分依据也放不下时不返回任何正文."""
    tiny = EvidenceBudget(char_budget=12, token_budget=8, max_items=5)
    plan = select_sets(sample(), specs=SPECS, budget=tiny)
    assert plan.order == ()
    assert plan.rendered == ""
    assert plan.missing_facets == frozenset({"scope", "amount"})


def test_result_is_stable_under_input_permutation() -> None:
    """排序稳定性: 输入顺序置换不改变交付结果."""
    base = sample()
    reference = select_sets(base, specs=SPECS, budget=BIG)
    for shift in range(1, len(base)):
        rotated = base[shift:] + base[:shift]
        plan = select_sets(rotated, specs=SPECS, budget=BIG)
        assert plan.order == reference.order
        assert plan.rendered == reference.rendered


def test_large_pool_stays_within_budget_and_time() -> None:
    """超大候选池: 交付条数受限, 耗时保持可接受."""
    pool = []
    for index in range(200):
        pool.append(
            dataclasses.replace(
                sample()[index % len(sample())],
                id=f"X{index}",
                score=1.0 - index / 1000,
            )
        )
    started = time.perf_counter()
    plan = select_sets(pool, specs=SPECS, budget=BIG, max_candidates=64)
    elapsed = time.perf_counter() - started
    assert len(plan.order) <= 64
    assert plan.total_chars <= BIG.char_budget
    assert elapsed < 5.0


def test_greedy_matches_offline_exhaustive_reference() -> None:
    """小候选池下, 在线贪心与离线穷举覆盖到同样的子问题."""
    plan = select_sets(sample(), specs=SPECS, budget=BIG)
    reference = exhaustive_reference(sample(), specs=SPECS, budget=BIG)
    assert plan.covered_facets == reference.covered


def test_amount_only_candidate_is_not_read_as_beijing_standard() -> None:
    """只有金额依据时, 不得把 650 元当成北京标准, 必须带覆盖边界说明."""
    only_amount = [candidate for candidate in sample() if candidate.id == "E"]
    plan = select_sets(only_amount, specs=SPECS, budget=BIG)
    assert plan.order == ("E",)
    assert "650" in plan.rendered
    assert "北京" not in plan.rendered
    assert plan.covered_facets == frozenset({"amount"})
    assert plan.missing_facets == frozenset({"scope"})
    assert "适用关系" in plan.rendered


def test_general_rule_and_exception_from_different_revisions_are_not_joined() -> None:
    """跨版本的一般规则与例外不得拼成一个结论."""
    general = dataclasses.replace(
        sample()[0],
        id="G0",
        revision="2023",
        text="国内出差住宿费按一般规定执行，上限 500 元。",
    )
    exception = dataclasses.replace(
        sample()[4],
        id="G1",
        revision="2024",
        text="乙表：国内出差住宿费上限 650 元。",
        requires=frozenset({"G0"}),
    )
    plan = select_sets([general, exception], specs=SPECS, budget=BIG)
    assert len(plan.groups) == 1
    assert plan.groups[0].members == ("G1",)
    assert plan.groups[0].complete is False


def test_invalid_budget_and_facet_are_rejected() -> None:
    """异常路径: 非法预算与非法子问题规格直接拒绝."""
    with pytest.raises(EvidenceSetError):
        EvidenceBudget(char_budget=0)
    with pytest.raises(EvidenceSetError):
        FacetSpec("")
    with pytest.raises(EvidenceSetError):
        FacetSpec("scope", weight=0.0)


def test_exhaustive_reference_refuses_oversized_pool() -> None:
    """异常路径: 离线穷举遇到过大候选池直接拒绝, 不做无界枚举."""
    pool = [
        dataclasses.replace(
            sample()[4],
            id=f"Y{index}",
            text=f"乙表第{index}版：国内出差住宿费上限 {600 + index} 元。",
            aliases=(),
        )
        for index in range(20)
    ]
    with pytest.raises(EvidenceSetError, match="too many variants"):
        exhaustive_reference(pool, specs=SPECS, budget=BIG)


def test_registered_group_from_upstream_is_delivered_together() -> None:
    """上游登记的支持组按整组交付, 不拆开."""
    candidates = [
        dataclasses.replace(
            candidate,
            requires=frozenset({"E"}) if candidate.id == "D" else frozenset(),
        )
        for candidate in sample()
    ]
    plan = select_sets(
        candidates,
        specs=SPECS,
        budget=BIG,
        registered_groups={"support-1": ("D", "E")},
    )
    assert plan.order == ("D", "E")
    assert [group.key for group in plan.groups] == ["D+E"]
