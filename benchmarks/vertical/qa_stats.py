"""问答结果的配对统计与答案抽取敏感性分析.

从 ``qa_report.py`` 拆出：McNemar 精确检验只依赖逐题二值结果；敏感性分析
只读 ``answer_raw``，不改主指标。
"""

from __future__ import annotations

import math
import random
from typing import Any

from benchmarks.vertical.qa_text import score_answer


def paired_binary(
    rows: list[dict[str, Any]], base: str, arm: str, field: str
) -> dict[str, Any]:
    """对同一批题做二值指标的配对比较（McNemar 口径）.

    只统计两臂都有结果的题：``base_only`` = 仅 baseline 成功，``arm_only``
    = 仅对照臂成功。差异的显著性用精确二项检验（双侧），避免把独立比例
    当成配对样本而高估显著性。
    """
    base_only = arm_only = both = neither = 0
    for row in rows:
        left = row.get("arms", {}).get(base)
        right = row.get("arms", {}).get(arm)
        if left is None or right is None:
            continue
        a = bool(left.get(field))
        b = bool(right.get(field))
        if a and b:
            both += 1
        elif a:
            base_only += 1
        elif b:
            arm_only += 1
        else:
            neither += 1
    discordant = base_only + arm_only
    p_value: float | None = None
    if discordant:
        # 无差异下 arm_only ~ Binomial(discordant, 0.5)；取较少一侧的双尾。
        k = min(base_only, arm_only)
        tail = sum(math.comb(discordant, i) for i in range(k + 1)) / (2**discordant)
        p_value = min(1.0, 2 * tail)
    return {
        "field": field,
        "paired_cases": base_only + arm_only + both + neither,
        "both_success": both,
        "base_only_success": base_only,
        "arm_only_success": arm_only,
        "both_fail": neither,
        "mcnemar_p_exact_two_sided": round(p_value, 6) if p_value is not None else None,
    }


def paired_significance(
    report: dict[str, Any], baseline: str | None = None
) -> dict[str, Any]:
    """对每个对照臂给出相对 ``baseline`` 的配对检验；默认首个臂."""
    arms = list(report.get("run_metadata", {}).get("arms", []))
    rows = report.get("rows") or []
    if not arms or not rows:
        return {}
    base = baseline or arms[0]
    if base not in arms:
        raise ValueError(f"baseline arm not found: {base}")
    result: dict[str, Any] = {}
    for arm in arms:
        if arm == base:
            continue
        result[f"{arm} - {base}"] = {
            "substring": paired_binary(rows, base, arm, "substring"),
            "abstained": paired_binary(rows, base, arm, "abstained"),
            "f1_bootstrap": paired_f1_bootstrap(rows, base, arm),
        }
    return result


def paired_f1_bootstrap(
    rows: list[dict[str, Any]],
    base: str,
    arm: str,
    *,
    iterations: int = 2000,
    seed: int = 17,
) -> dict[str, Any]:
    """配对 bootstrap 估计平均 F1 差值的 95% 区间（固定随机种子）.

    只使用两臂都有 ``f1`` 的题；重采样单位是 question，避免把同题两臂当成
    独立样本。区间是探索性效应量，不替代预注册的 McNemar 结论。
    """
    deltas: list[float] = []
    for row in rows:
        left = row.get("arms", {}).get(base)
        right = row.get("arms", {}).get(arm)
        if left is None or right is None:
            continue
        deltas.append(float(right.get("f1") or 0.0) - float(left.get("f1") or 0.0))
    if not deltas or iterations <= 0:
        return {
            "paired_cases": len(deltas),
            "mean_f1_delta": None,
            "ci95_low": None,
            "ci95_high": None,
            "iterations": iterations,
            "seed": seed,
        }
    observed = sum(deltas) / len(deltas)
    rng = random.Random(seed)
    means: list[float] = []
    for _ in range(iterations):
        sample = [deltas[rng.randrange(len(deltas))] for _ in deltas]
        means.append(sum(sample) / len(sample))
    means.sort()
    low_index = max(0, int(0.025 * (iterations - 1)))
    high_index = min(iterations - 1, int(0.975 * (iterations - 1)))
    return {
        "paired_cases": len(deltas),
        "mean_f1_delta": round(observed, 4),
        "ci95_low": round(means[low_index], 4),
        "ci95_high": round(means[high_index], 4),
        "iterations": iterations,
        "seed": seed,
        "method": "question-level paired percentile bootstrap",
    }


def raw_answer_sensitivity(report: dict[str, Any]) -> dict[str, Any]:
    """敏感性分析：首行抽取口径 vs 完整原始输出的 substring 命中.

    v2 主口径只取模型输出首行，而 128 token 截断常让首行只是引导语。这里
    不改主指标，只给出"若对完整 answer_raw 做宽松 substring 匹配"的上界，
    并统计因首行抽取而丢掉的命中。旧结果没有 ``answer_raw`` 时跳过该臂。
    """
    rows = report.get("rows") or []
    arms = list(report.get("run_metadata", {}).get("arms", []))
    result: dict[str, Any] = {}
    for arm in arms:
        answered = compared = truncated = extracted_hits = raw_hits = 0
        raw_only = extracted_only = 0
        for row in rows:
            values = row.get("arms", {}).get(arm)
            if not values or values.get("abstained"):
                continue
            answered += 1
            if values.get("eval_tokens") == 128:
                truncated += 1
            raw = values.get("answer_raw")
            if raw is None:
                continue
            golds = row.get("gold_answer") or []
            if isinstance(golds, str):
                golds = [golds]
            extracted = bool(values.get("substring"))
            full = score_answer(str(raw), [str(item) for item in golds])["substring"]
            compared += 1
            extracted_hits += int(extracted)
            raw_hits += int(full)
            raw_only += int(full and not extracted)
            extracted_only += int(extracted and not full)
        if not compared:
            continue
        result[arm] = {
            "answered": answered,
            "truncated_at_128_tokens": truncated,
            "compared": compared,
            "extracted_accuracy": round(extracted_hits / compared, 4),
            "full_raw_substring_accuracy": round(raw_hits / compared, 4),
            "raw_only_hits": raw_only,
            "extracted_only_hits": extracted_only,
        }
    return result
