"""配对统计: 区间估计与显著性检验。

样本量是硬约束。本模块只在**不一致的题对数量**足够时才给显著性判断, 否则
如实写「样本不足」, 不把两题的改动作成结论。区间用固定随机种子的配对自助法,
因此每次运行结果可复现。
"""

from __future__ import annotations

import random
from collections.abc import Sequence
from typing import Any

# 不一致题对少于这个数时, 不做显著性判断。
MIN_DISCORDANT = 10
# 自助重采样次数; 固定种子保证可复现。
BOOTSTRAP_ITERATIONS = 2000
BOOTSTRAP_SEED = 20241214


def mcnemar_exact(b: int, c: int) -> float | None:
    """不一致题对的精确二项检验 p 值（双侧）。

    ``b`` 是基线对而实验组错的题数, ``c`` 是基线错而实验组对的题数。返回
    ``None`` 表示不一致题对太少, 不做判断。
    """
    total = b + c
    if total < MIN_DISCORDANT:
        return None
    lower = min(b, c)
    tail = sum(_binomial_coefficient(total, k) for k in range(0, lower + 1))
    hits = tail * (2 ** (total - lower))
    p = hits / (2 ** total)
    return float(min(1.0, 2 * p))


def _binomial_coefficient(n: int, k: int) -> int:
    """组合数 C(n, k)。"""
    result = 1
    for index in range(k):
        result = result * (n - index) // (index + 1)
    return result


def paired_bootstrap_ci(
    baseline: Sequence[bool],
    candidate: Sequence[bool],
    *,
    iterations: int = BOOTSTRAP_ITERATIONS,
    seed: int = BOOTSTRAP_SEED,
) -> dict[str, Any]:
    """成对全对率的差值区间（配对自助法, 固定种子）。"""
    size = min(len(baseline), len(candidate))
    if size == 0:
        return {
            "n_pairs": 0,
            "mean_difference": None,
            "low": None,
            "high": None,
            "iterations": iterations,
            "seed": seed,
            "status": "未测",
        }
    pairs = [
        (1 if baseline[index] else 0, 1 if candidate[index] else 0) for index in range(size)
    ]
    difference = sum(second - first for first, second in pairs) / size
    rng = random.Random(seed)
    samples: list[float] = []
    for _ in range(iterations):
        total = 0
        for _ in range(size):
            first, second = pairs[rng.randrange(size)]
            total += second - first
        samples.append(total / size)
    samples.sort()
    low = samples[int(0.025 * (iterations - 1))]
    high = samples[int(0.975 * (iterations - 1))]
    return {
        "n_pairs": size,
        "mean_difference": difference,
        "low": low,
        "high": high,
        "iterations": iterations,
        "seed": seed,
        "status": "measured",
    }


def paired_summary(
    baseline: Sequence[bool],
    candidate: Sequence[bool],
) -> dict[str, Any]:
    """配对对照的完整统计: 改对、改错、差值区间与显著性判断。"""
    size = min(len(baseline), len(candidate))
    fixed = sum(1 for index in range(size) if not baseline[index] and candidate[index])
    broken = sum(1 for index in range(size) if baseline[index] and not candidate[index])
    discordant = fixed + broken
    p_value = mcnemar_exact(broken, fixed)
    interval = paired_bootstrap_ci(baseline, candidate)
    if p_value is None:
        significance = (
            f"不一致题对只有 {discordant} 个（低于 {MIN_DISCORDANT}）, 样本不足, 不做显著性判断"
        )
    else:
        significance = f"精确二项检验 p={p_value:.4f}"
    return {
        "pairs": size,
        "fixed": fixed,
        "broken": broken,
        "discordant": discordant,
        "paired_both_correct_delta": interval["mean_difference"],
        "confidence_interval": interval,
        "significance": significance,
        "p_value": p_value,
        "conclusion": (
            "改对显著多于改错" if p_value is not None and p_value < 0.05 and fixed > broken
            else "改错多于改错" if p_value is not None and p_value < 0.05 and broken > fixed
            else "差异不显著, 不得据此宣称收益"
        ),
    }


__all__ = [
    "BOOTSTRAP_ITERATIONS",
    "BOOTSTRAP_SEED",
    "MIN_DISCORDANT",
    "mcnemar_exact",
    "paired_bootstrap_ci",
    "paired_summary",
]
