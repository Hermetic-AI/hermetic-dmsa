"""条件化证据交付规则版的测试（方案 §4.2: 可关闭的规则版）.

覆盖: 最小证据集的同源去重与优先级截断、被否定证据抑制不再投喂、
缺条件/条件相反标记未知并暂缓推荐、卡住补读建议的三种触发、
功劳台账的阶段单调性, 以及交付视图从检索命中的构造。
"""

from __future__ import annotations

from itertools import permutations

import pytest

from dmsa.gradient.conditional_delivery import (
    CONDITIONAL_DELIVERY_VERSION,
    MINIMAL_SET_LIMIT,
    RECHECK_FAILURE_THRESHOLD,
    ContributionLedger,
    EvidenceUnit,
    plan_delivery,
)


def unit(
    source_id: str,
    content: str,
    *,
    outcome: str = "unknown",
    conditions: tuple[tuple[str, str], ...] = (),
    check: str | None = None,
    refuted: bool = False,
    stale: bool = False,
) -> EvidenceUnit:
    """构造一条候选证据."""
    return EvidenceUnit(
        source_id=source_id,
        content=content,
        outcome=outcome,
        conditions=conditions,
        discriminating_check=check,
        refuted=refuted,
        stale=stale,
    )


def test_minimal_set_dedupes_and_prioritizes() -> None:
    """正常路径: 同源重复只留一个代表, 最小集按「结论→检查→来源」截断."""
    units = [
        unit("dup-a", "缓存读取要带租户键，否则会串数据。", outcome="reported_success"),
        unit("dup-b", "缓存读取要带租户键，否则会串数据。", outcome="reported_success"),
        unit(
            "check-1",
            "tests/test_cache.py::test_tenant PASSED",
            check="tests/test_cache.py::test_tenant",
        ),
        unit("filler-1", "另一条无关经验", outcome="reported_success"),
        unit("filler-2", "再一条无关经验", outcome="reported_success"),
        unit("filler-3", "第三条无关经验", outcome="reported_success"),
    ]
    plan = plan_delivery(units)
    assert len(plan.minimal) == MINIMAL_SET_LIMIT
    assert plan.minimal[0].source_id == "dup-a"
    assert "dup-b" not in [u.source_id for u in plan.minimal]  # 同源重复不重复投喂
    assert plan.suppressed_ids == ()


def test_minimal_selection_is_order_independent_across_condition_variants() -> None:
    """反例（2026-12-13 复现）: 同一修法、条件各不相同的卡换序, 不再改变交付结果.

    先分桶（条件对齐 / 条件未知）再在桶内去重: 正确平台的卡在全部 3×6=18 种
    组合里都入选最小集; 无任务条件时全部条件未知, 桶内去重只留一个代表。
    """
    platforms = ("linux", "macos", "windows")
    cards = [
        unit(name, "Same fix passed.", outcome="reported_success", conditions=(("platform", name),))
        for name in platforms
    ]

    def picks_first(order: tuple[EvidenceUnit, ...], env: str) -> bool:
        plan = plan_delivery(order, task_conditions=(("platform", env),))
        return [u.source_id for u in plan.minimal] == [env]

    orders = tuple(permutations(cards))
    results = [picks_first(order, env) for env in platforms for order in orders]
    assert all(results)  # 18/18, 与输入顺序无关
    unconditional = plan_delivery(cards)
    assert unconditional.minimal == ()
    assert [u.source_id for u in unconditional.conditional_unknown] in (
        ["linux"],
        ["macos"],
        ["windows"],
    )  # 同文异条件的卡在桶内去重, 只留一个代表
    assert unconditional.missing_conditions == ("platform",)


def test_refuted_evidence_is_suppressed_not_refed() -> None:
    """核心规则: 证据已被否定, 整体抑制, 不再重复塞给模型."""
    units = [
        unit("refuted-1", "旧的错误结论", refuted=True),
        unit("ok-1", "有效结论", outcome="reported_success"),
    ]
    plan = plan_delivery(units)
    assert plan.suppressed_ids == ("refuted-1",)
    assert [u.source_id for u in plan.minimal] == ["ok-1"]


def test_missing_or_conflicting_conditions_defer_recommendation() -> None:
    """缺条件重查: 带条件的卡缺任务取值或取值相反时标记未知、暂缓推荐."""
    units = [
        unit("cond-card", "读旧价格是过期太慢", conditions=(("cache_key", "tenant"),)),
    ]
    plan = plan_delivery(units, task_conditions=(("cache_key", "user"),))
    assert plan.conditional_unknown[0].source_id == "cond-card"
    assert plan.missing_conditions == ("cache_key",)
    assert plan.minimal == ()  # 条件未知时暂缓推荐补丁
    plan = plan_delivery(units)  # 任务没提供任何条件 → 缺失
    assert bool(plan.conditional_unknown)
    assert plan.missing_conditions == ("cache_key",)
    aligned = plan_delivery(units, task_conditions=(("cache_key", "tenant"),))
    assert aligned.minimal[0].source_id == "cond-card"
    assert aligned.missing_conditions == ()


def test_conditionless_units_are_not_flagged() -> None:
    """边界条件: 无条件的卡不受缺条件规则影响."""
    plan = plan_delivery([unit("plain", "无条件结论", outcome="reported_success")])
    assert plan.conditional_unknown == ()
    assert plan.missing_conditions == ()
    assert plan.minimal[0].source_id == "plain"


def test_recheck_requests_on_repeat_failure_and_conflict() -> None:
    """卡住再补读: 重复失败、新旧冲突、缺前提各自产出建议; 只记录不取数."""
    units = [
        unit("card", "结论", outcome="reported_success", conditions=(("cache_key", "tenant"),))
    ]
    quiet = plan_delivery([unit("plain", "结论", outcome="reported_success")])
    assert quiet.recheck_requests == ()  # 无卡住信号时不产生建议
    stuck = plan_delivery(units, repeat_failures=RECHECK_FAILURE_THRESHOLD)
    assert any(r.reason == "repeat_failure" for r in stuck.recheck_requests)
    conflict = plan_delivery([unit("card", "结论")], conflict_detected=True)
    assert any(
        r.reason == "conflict" and r.target == "current source"
        for r in conflict.recheck_requests
    )
    pending = plan_delivery(units)
    assert any(r.reason == "missing_precondition" for r in pending.recheck_requests)


def test_stale_units_ranked_behind_fresh() -> None:
    """边界条件: 当前代码未变的结论优先, 过期锚点靠后仍可交付."""
    units = [
        unit("stale-card", "旧实现的做法", outcome="reported_success", stale=True),
        unit("fresh-card", "现行实现的做法", outcome="reported_success"),
    ]
    plan = plan_delivery(units)
    assert plan.minimal[0].source_id == "fresh-card"
    assert plan.minimal[1].source_id == "stale-card"


def test_contribution_ledger_stage_monotonic() -> None:
    """正常路径: 台账记录最远到达阶段, 倒退/重复幂等, 未知阶段拒绝."""
    ledger = ContributionLedger()
    ledger.record("s1", "retrieved")
    ledger.record("s1", "delivered")
    ledger.record("s1", "delivered")  # 幂等
    ledger.record("s1", "check_executed")
    ledger.record("s1", "retrieved")  # 倒退: 忽略
    with pytest.raises(ValueError, match="unknown contribution stage"):
        ledger.record("s2", "archived")
    ledger.record("s1", "passed")
    snapshot = ledger.snapshot()
    assert snapshot["stages"] == {"s1": "passed"}
    assert snapshot["per_stage"]["passed"] == 1
    assert snapshot["version"] == CONDITIONAL_DELIVERY_VERSION


def test_evidence_unit_from_hit_parses_content() -> None:
    """正常路径: 交付视图从检索命中解析结局与检查节点, 可覆盖字段."""

    class FakeHit:
        id = "chunk-1"
        content = (
            "[request=r1 outcome=reported_success]\n"
            "验证: tests/test_cache.py::test_tenant PASSED"
        )

    parsed = EvidenceUnit.from_hit(FakeHit())
    assert parsed.source_id == "chunk-1"
    assert parsed.outcome == "reported_success"
    assert parsed.discriminating_check == "tests/test_cache.py::test_tenant"
    pinned = EvidenceUnit.from_hit(FakeHit(), conditions=(("cache_key", "user"),))
    assert pinned.conditions == (("cache_key", "user"),)


def test_plan_delivery_serializable() -> None:
    """边界条件: 交付计划可序列化并携带规则版本."""
    plan = plan_delivery([unit("a", "结论", outcome="reported_success")])
    payload = plan.to_dict()
    assert payload["version"] == CONDITIONAL_DELIVERY_VERSION
    assert payload["minimal"] == ["a"]
