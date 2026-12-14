"""四臂证据供给 harness 的测试（方案 §5.2 第二轮「找原因」）.

覆盖: A 全池截断、B 自动挑区分性（任务条件显式传入, 空集合法不回退）、
C 人工挑、D 同源同长且不含区分性内容（调用方显式给出清单, 不换行补齐）、
对照有效性校验（字符与 token 同时等长 + 泄漏核对）、臂名与前置条件校验、
按判读顺序的覆盖对比。
"""

from __future__ import annotations

import pytest

from benchmarks.coding.supply_arms import (
    ARM_A,
    ARM_B,
    ARM_C,
    ARM_D,
    ARMS,
    ArmSupply,
    build_arm,
    contrast_validity,
    coverage_compare,
)
from dmsa.errors import DMSAError
from dmsa.gradient.conditional_delivery import EvidenceUnit

CHECK = "tests/test_cache.py::test_tenant_isolation"
FIX_LINE = "include the tenant id in the cache key"
# D 臂的区分性内容清单: 检查节点 + 修法要点行 —— 只排检查节点会漏掉修法本身。
MARKERS = (CHECK, FIX_LINE)


def pool() -> list[EvidenceUnit]:
    """构造同一来源池: 一条区分性结论 + 两条相关但不区分的片段（纯 ASCII, 便于等长对照）."""
    neutral_long = (
        "Background on tenant cache keys, lookup order and hit accounting, "
        "enough neutral material to build a same-length contrast arm without any fix."
    )
    return [
        EvidenceUnit(
            source_id="u1",
            content="Fix: " + FIX_LINE + ".\nVerify: " + CHECK + " PASSED",
            outcome="reported_success",
            discriminating_check=CHECK,
        ),
        EvidenceUnit(source_id="u2", content=neutral_long),
        EvidenceUnit(
            source_id="u3", content="Tenant cache test structure notes without any check result."
        ),
    ]


def oracle() -> list[EvidenceUnit]:
    """人工挑的可区分证据."""
    return [pool()[0]]


def test_arm_a_takes_full_pool_within_budget() -> None:
    """A 臂: 来源池按原顺序全量拼接并截断到预算."""
    supply = build_arm(ARM_A, pool(), budget_chars=60)
    assert supply.n_units == 3
    assert supply.chars == 60
    assert supply.text == "\n".join(u.content for u in pool())[:60]


def test_arm_b_auto_selects_discriminating_first() -> None:
    """B 臂: 系统自动挑的最小集以区分性结论领衔."""
    supply = build_arm(ARM_B, pool(), budget_chars=2048)
    assert CHECK in supply.checks
    assert FIX_LINE in supply.text  # 区分性结论（u1）的正文进入 B 臂供给


def test_arm_b_passes_task_conditions_and_empty_supply_is_legal() -> None:
    """B 臂: 任务条件显式传入; 条件全部错开时最小集为空, 空供给合法, 不回退到池首项."""
    platforms = ("linux", "macos", "windows")
    cards = [
        EvidenceUnit(
            source_id=name,
            content="Same fix passed.",
            outcome="reported_success",
            conditions=(("platform", name),),
        )
        for name in platforms
    ]
    hit = build_arm(ARM_B, cards, budget_chars=2048, task_conditions=(("platform", "macos"),))
    assert hit.n_units == 1
    assert hit.text == "Same fix passed."
    miss = build_arm(ARM_B, cards, budget_chars=2048, task_conditions=(("platform", "openbsd"),))
    assert miss.n_units == 0
    assert miss.text == ""
    assert miss.checks == ()


def test_arm_b_never_returns_refuted_evidence() -> None:
    """反例（2026-12-13 复现）: 池里只有已反驳的卡时, B 臂返回空供给而不是池首项正文."""
    refuted = EvidenceUnit(
        source_id="r1",
        content="Refuted: the cache key does not need the tenant id.",
        refuted=True,
    )
    supply = build_arm(ARM_B, [refuted], budget_chars=2048)
    assert supply.n_units == 0
    assert supply.text == ""
    assert "Refuted" not in supply.text


def test_arm_c_takes_exactly_the_oracle() -> None:
    """C 臂: 人工挑的证据原文交付."""
    supply = build_arm(ARM_C, pool(), oracle=oracle(), budget_chars=2048)
    assert supply.n_units == 1
    assert supply.text == oracle()[0].content
    assert supply.checks == (CHECK,)


def test_arm_d_is_same_length_and_leaks_no_discriminating_content() -> None:
    """D 臂: 与 C 字符与 token 同时等长、主题相关、不含任何区分性内容."""
    supply_c = build_arm(ARM_C, pool(), oracle=oracle(), budget_chars=2048)
    supply_d = build_arm(
        ARM_D, pool(), oracle=oracle(), budget_chars=2048, discriminating=MARKERS
    )
    report = contrast_validity(supply_c, supply_d, discriminating=MARKERS)
    assert report["same_length"]
    assert report["token_equal"]
    assert report["leaked_discriminating"] == []
    assert report["valid_contrast"]
    for marker in MARKERS:
        assert marker not in supply_d.text
    assert CHECK not in supply_d.checks


def test_arm_d_requires_explicit_discriminating_content() -> None:
    """异常路径: D 臂必须显式拿到区分性内容清单 —— 只排检查节点会漏掉修法本身."""
    with pytest.raises(DMSAError, match="discriminating"):
        build_arm(ARM_D, pool(), oracle=oracle(), budget_chars=2048)


def test_arm_d_without_enough_neutral_material_stays_short() -> None:
    """边界条件: 中性材料不足时 D 臂比 C 短, 如实交短文本, 不用换行补齐凑等长."""
    leaky_pool = [
        EvidenceUnit(
            source_id="u1",
            content="Fix: " + FIX_LINE + ".\nVerify: " + CHECK + " PASSED",
            outcome="reported_success",
            discriminating_check=CHECK,
        ),
        # 唯一的相关片段带着修法要点: 对 D 而言是区分性内容, 必须排除
        EvidenceUnit(source_id="u2", content="Note: " + FIX_LINE + ", see " + CHECK),
    ]
    supply_c = build_arm(ARM_C, leaky_pool, oracle=leaky_pool[:1], budget_chars=2048)
    supply_d = build_arm(
        ARM_D, leaky_pool, oracle=leaky_pool[:1], budget_chars=2048, discriminating=MARKERS
    )
    assert supply_d.chars < supply_c.chars
    assert not supply_d.text.endswith("\n" * 8)
    report = contrast_validity(supply_c, supply_d, discriminating=MARKERS)
    assert not report["valid_contrast"]
    assert report["verdict"] == "invalid_contrast"


def test_contrast_validity_flags_leak_length_tokens_and_unverified() -> None:
    """对照有效性: 泄漏、长度不等、token 不等、未提供区分性清单各自如实判定."""
    markers = (CHECK,)
    supply_c = ArmSupply(ARM_C, "body " + CHECK, 1, (CHECK,), len("body " + CHECK))
    same_body = "body " + "x" * len(CHECK)
    good_d = ArmSupply(ARM_D, same_body, 1, (), len(same_body))
    assert contrast_validity(supply_c, good_d, discriminating=markers)["valid_contrast"]
    leak_d = ArmSupply(ARM_D, supply_c.text, 1, (CHECK,), supply_c.chars)
    report = contrast_validity(supply_c, leak_d, discriminating=markers)
    assert not report["valid_contrast"]
    assert report["leaked_discriminating"] == [CHECK]
    short_d = ArmSupply(ARM_D, "短", 1, (), 1)
    assert not contrast_validity(supply_c, short_d, discriminating=markers)["same_length"]
    # 字符等长但 CJK 组成不同 → token 不等, 如实判无效
    ascii_c = ArmSupply(ARM_C, "aaaa", 1, (), 4)
    cjk_d = ArmSupply(ARM_D, "一二三四", 1, (), 4)
    report = contrast_validity(ascii_c, cjk_d, discriminating=markers)
    assert report["same_length"]
    assert not report["token_equal"]
    assert not report["valid_contrast"]
    # 未提供区分性清单时无法核对泄漏: unverified, 不默认通过
    unverified = contrast_validity(supply_c, good_d)
    assert unverified["verdict"] == "unverified_contrast"
    assert not unverified["valid_contrast"]


def test_arm_c_and_d_require_oracle() -> None:
    """异常路径: C/D 臂缺人工证据时拒绝构造; D 臂还必须拿到区分性内容清单."""
    with pytest.raises(DMSAError, match="oracle"):
        build_arm(ARM_C, pool(), budget_chars=100)
    with pytest.raises(DMSAError, match="oracle"):
        build_arm(ARM_D, pool(), budget_chars=100)
    with pytest.raises(DMSAError, match="discriminating"):
        build_arm(ARM_D, pool(), oracle=oracle(), budget_chars=100)
    with pytest.raises(ValueError, match="unknown supply arm"):
        build_arm("E_mystery", pool(), budget_chars=100)


def test_coverage_compare_reports_per_arm_and_b_gap() -> None:
    """正常路径: 覆盖对比给出每臂摘要与 B 相对 C 目标的缺口."""
    supplies = [
        build_arm(
            arm,
            pool(),
            oracle=oracle(),
            budget_chars=2048,
            discriminating=MARKERS if arm == ARM_D else (),
        )
        for arm in ARMS
    ]
    report = coverage_compare(supplies)
    assert report["missing_arms"] == []
    assert {row["arm"] for row in report["arms"]} == set(ARMS)
    assert "note" in report
