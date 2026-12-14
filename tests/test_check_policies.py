"""主动核验检查策略的测试（goal 提示词 P1-A）.

覆盖五种策略的选择结果、同一 (来源, 检查) 去重、固定种子的可重复性,
以及未知策略 / 负预算 / 越界字段三类异常。
"""

from __future__ import annotations

import pytest

from benchmarks.coding.check_policies import Checkable, need_of, select_checks
from benchmarks.coding.pilot_arms import PilotError


def units() -> list[Checkable]:
    """四条待查检查: 名次 0..3, 成本 = 节点 id 长度, 需求各不相同。"""
    return [
        Checkable("u1", "tests/test_a.py::test_long_name_here", cost=36, need=0.2, rank=0),
        Checkable("u2", "tests/test_b.py::test_x", cost=24, need=1.0, rank=1),
        Checkable("u3", "tests/test_c.py::test_mid", cost=27, need=0.6, rank=2),
        Checkable("u4", "tests/test_d.py::test_y", cost=24, need=0.6, rank=3),
    ]


def test_never_and_zero_budget_select_nothing() -> None:
    """边界条件: never 策略或预算为 0 时一条都不查。"""
    assert select_checks(units(), "never", budget=5) == []
    assert select_checks(units(), "always", budget=0) == []


def test_always_takes_by_retrieval_rank() -> None:
    """正常路径: always 按检索名次取满预算, 返回仍按名次排序。"""
    picked = select_checks(units(), "always", budget=2)
    assert [unit.unit_id for unit in picked] == ["u1", "u2"]


def test_cheapest_prefers_short_receipts_then_rank() -> None:
    """正常路径: cheapest 先取成本最低的, 同成本按名次。"""
    picked = select_checks(units(), "cheapest", budget=2)
    assert [unit.unit_id for unit in picked] == ["u2", "u4"]


def test_active_prefers_highest_information_need() -> None:
    """正常路径: active 先查信息需求最高的, 同需求取成本低的。"""
    picked = select_checks(units(), "active", budget=3)
    assert [unit.unit_id for unit in picked] == ["u2", "u4", "u3"]


def test_random_is_seeded_and_respects_budget() -> None:
    """正常路径: random 同种子结果相同、不同种子可以不同, 条数不超过预算。"""
    first = select_checks(units(), "random", budget=2, seed=7)
    again = select_checks(units(), "random", budget=2, seed=7)
    assert [unit.unit_id for unit in first] == [unit.unit_id for unit in again]
    assert len(first) == 2
    assert len(select_checks(units(), "random", budget=99, seed=7)) == 4


def test_duplicate_unit_and_check_counted_once() -> None:
    """边界条件: 同一 (来源, 检查) 重复出现只保留一条。"""
    doubled = [*units(), *units()]
    assert len(select_checks(doubled, "always", budget=10)) == 4


@pytest.mark.parametrize(
    ("policy", "budget", "match"),
    [("sometimes", 2, "unknown check policy"), ("always", -1, "non-negative")],
)
def test_invalid_policy_or_budget_rejected(policy: str, budget: int, match: str) -> None:
    """异常路径: 未知策略与负预算都拒绝。"""
    with pytest.raises(PilotError, match=match):
        select_checks(units(), policy, budget=budget)


@pytest.mark.parametrize(
    "kwargs",
    [{"need": 1.5}, {"cost": -1}, {"rank": -2}, {"unit_id": "", "check": ""}],
)
def test_checkable_fields_are_validated(kwargs: dict[str, object]) -> None:
    """异常路径: 需求、成本、名次越界或标识为空直接拒绝。"""
    with pytest.raises(PilotError):
        Checkable(**{"unit_id": "u", "check": "c", **kwargs})  # type: ignore[arg-type]


def test_need_of_orders_uncertainty() -> None:
    """正常路径: 条件未知 > 结果未判定 > 结果明确, 并随名次衰减。"""
    assert need_of(conditions_unknown=True, outcome="passed", rank=0) == 1.0
    assert need_of(conditions_unknown=False, outcome="unknown", rank=0) == 0.6
    assert need_of(conditions_unknown=False, outcome="passed", rank=0) == 0.2
    assert need_of(conditions_unknown=False, outcome="passed", rank=2) == 0.18
