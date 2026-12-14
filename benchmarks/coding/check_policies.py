"""主动核验的检查策略（goal 提示词 P1-A）: 同一预算下, 先查哪条记忆的检查.

主动核验版要与随机查、最便宜查、每次都查、从不查对照, 且**总预算相同**（检查和
补读都要计入）。本模块只做「选哪些检查」这一步纯决策, 不跑测试、不调模型:

- ``never``: 什么都不查;
- ``always``: 按检索名次把预算内的检查全部查一遍;
- ``random``: 固定种子的随机抽样, 抽满预算;
- ``cheapest``: 先查回执最短的检查（成本代理 = 检查节点 id 的字符数）;
- ``active``: 先查**信息需求最高**的检查 —— 条件未知、结果未判定的记忆最需要
  核验, 条件已知且结果明确的最不需要; 同需求时取成本低的。

预算是检查次数上限。五种策略之间唯一不同的是「选哪几条」, 条数上限相同, 所以
后续花掉的检查与补读成本可比。随机策略用固定种子, 同一输入永远给出同一选择。
"""

from __future__ import annotations

import random
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from benchmarks.coding.pilot_arms import PilotError

CHECK_POLICIES: tuple[str, ...] = ("active", "random", "cheapest", "always", "never")
NEED_UNKNOWN_CONDITIONS = 1.0
NEED_UNKNOWN_OUTCOME = 0.6
NEED_REPORTED_OUTCOME = 0.2
RANK_DECAY = 0.05


@dataclass(frozen=True)
class Checkable:
    """一条可核验的记忆: 它绑定的检查节点、成本代理、信息需求与检索名次."""

    unit_id: str
    check: str
    cost: int = 1
    need: float = 0.0
    rank: int = 0

    def __post_init__(self) -> None:
        """成本、需求与名次越界直接拒绝, 不静默截断。"""
        if not self.unit_id or not self.check:
            raise PilotError("checkable requires unit_id and check")
        if self.cost < 0 or self.rank < 0:
            raise PilotError(f"checkable cost/rank must be non-negative: {self}")
        if not 0.0 <= self.need <= 1.0:
            raise PilotError(f"checkable need must be in [0, 1]: {self.need}")


def need_of(*, conditions_unknown: bool, outcome: str, rank: int) -> float:
    """一条记忆的核验信息需求: 越不确定越需要查, 再按检索名次衰减。"""
    if conditions_unknown:
        base = NEED_UNKNOWN_CONDITIONS
    elif outcome == "unknown":
        base = NEED_UNKNOWN_OUTCOME
    else:
        base = NEED_REPORTED_OUTCOME
    return round(base * max(0.0, 1.0 - RANK_DECAY * rank), 4)


def select_checks(
    units: Sequence[Checkable], policy: str, *, budget: int, seed: int = 42
) -> list[Checkable]:
    """按策略在预算内选出要执行的检查; 返回按检索名次排序的清单.

    同一 (来源, 检查) 只保留一条; 预算为 0 或策略为 ``never`` 时返回空。
    """
    if policy not in CHECK_POLICIES:
        raise PilotError(f"unknown check policy: {policy}")
    if budget < 0:
        raise PilotError(f"check budget must be non-negative, got {budget}")
    unique: dict[tuple[str, str], Checkable] = {}
    for unit in units:
        unique.setdefault((unit.unit_id, unit.check), unit)
    ordered = sorted(unique.values(), key=lambda unit: (unit.rank, unit.unit_id))
    if policy == "never" or not ordered or budget == 0:
        return []
    take = min(budget, len(ordered))
    if policy == "random":
        chosen = random.Random(seed).sample(ordered, take)
        return sorted(chosen, key=lambda unit: (unit.rank, unit.unit_id))
    keys: dict[str, tuple[Any, ...]] = {
        "cheapest": (lambda unit: (unit.cost, unit.rank, unit.unit_id)),
        "always": (lambda unit: (unit.rank, unit.unit_id)),
        "active": (lambda unit: (-unit.need, unit.cost, unit.rank, unit.unit_id)),
    }
    return sorted(ordered, key=keys[policy])[:take]
