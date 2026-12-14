"""评测样本抽样：固定种子、可复现、按题型分层.

 smoke 阶段直接取文件顺序前 N，导致 LoCoMo 前 20 题全是 category 2。
本模块把"抽多少"与"怎么评"分开：

- ``proportional``：各层按总体占比分配名额，层内至少 1 题（名额足够时），
  适合估计整体分布；
- ``balanced``：各层尽量等额，适合比较题型间差异；
- 层内用 ``random.Random(seed)`` 无放回抽样，最终按原始顺序返回，
  避免抽样顺序影响写入/缓存行为。

抽样只使用 ``question_type``，不读取答案或模型结果，避免按结果挑选样本。
"""

from __future__ import annotations

import random
from collections import OrderedDict
from typing import Any

from benchmarks.vertical.errors import VerticalDatasetError

STRATEGIES = ("proportional", "balanced")


def strata_of(records: list[dict[str, Any]]) -> OrderedDict[str, list[int]]:
    """按 ``question_type`` 收集原始下标，保持首次出现顺序."""
    strata: OrderedDict[str, list[int]] = OrderedDict()
    for index, record in enumerate(records):
        key = str(record.get("question_type") or "unknown")
        strata.setdefault(key, []).append(index)
    return strata


def _quotas(
    strata: OrderedDict[str, list[int]],
    limit: int,
    strategy: str,
) -> dict[str, int]:
    """计算各层名额；总量恰好为 min(limit, 总体)，且不超过各层容量."""
    if strategy not in STRATEGIES:
        raise VerticalDatasetError(f"unknown sampling strategy: {strategy}")
    if limit <= 0:
        raise VerticalDatasetError("limit must be positive")
    keys = list(strata)
    total = records_total(strata)
    if limit >= total:
        return {key: len(strata[key]) for key in keys}
    weights = {
        key: float(len(strata[key])) if strategy == "proportional" else 1.0
        for key in keys
    }
    weight_total = sum(weights.values())
    target = {key: limit * weights[key] / weight_total for key in keys}
    # 比例抽样且名额不少于层数时，先给每层 1 个保底名额；均衡抽样的
    # target 在 limit >= 层数时本来就至少为 1。
    minimum_one = strategy == "proportional" and limit >= len(keys)
    quotas = dict.fromkeys(keys, 1 if minimum_one else 0)
    remaining = limit - sum(quotas.values())
    # 逐层按 target - quota 的缺口分配，容量满的层退出；每轮给缺口最大者。
    while remaining > 0:
        candidates = [key for key in keys if quotas[key] < len(strata[key])]
        if not candidates:
            break
        key = max(candidates, key=lambda item: (target[item] - quotas[item], item))
        quotas[key] += 1
        remaining -= 1
    return quotas


def records_total(strata: OrderedDict[str, list[int]]) -> int:
    """返回各层总体记录数."""
    return sum(len(items) for items in strata.values())


def stratified_sample(
    records: list[dict[str, Any]],
    limit: int,
    *,
    seed: int = 20261207,
    strategy: str = "proportional",
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """按题型分层抽样，返回 (按原顺序排列的记录, 审计元数据).

    Raises:
        VerticalDatasetError: 空记录、limit 非正或策略未知。
    """
    if not records:
        raise VerticalDatasetError("cannot sample from empty records")
    strata = strata_of(records)
    quotas = _quotas(strata, limit, strategy)
    rng = random.Random(seed)
    selected_indices: list[int] = []
    for key, indices in strata.items():
        quota = quotas.get(key, 0)
        if quota <= 0:
            continue
        chosen = sorted(rng.sample(indices, quota))
        selected_indices.extend(chosen)
    selected_indices.sort()
    selected = [records[index] for index in selected_indices]
    metadata = {
        "mode": "stratified",
        "strategy": strategy,
        "seed": seed,
        "population": len(records),
        "requested": limit,
        "selected": len(selected),
        "strata_population": {key: len(value) for key, value in strata.items()},
        "strata_selected": {
            key: sum(
                1
                for index in selected_indices
                if str(records[index].get("question_type")) == key
            )
            for key in strata
        },
    }
    return selected, metadata
