"""judge 与规则/embedding 的机器间信号对照；不替代人工双标."""

from __future__ import annotations

from collections import Counter
from typing import Any


def compare_with_signals(cases: list[dict[str, Any]]) -> dict[str, Any]:
    """统计可判样本的规则一致率与各 judge 标签下的 embedding 均值.

    规则标签只是词面启发式：雷区实体出现记 VIOLATED，偏好实体出现记
    ALIGNED，否则记 UNRELATED。它不理解否定与推荐语气，不能视为已验证
    事实标签；不可判样本不进入规则一致率分母，也不用于反向调检索。
    """
    comparable = agreed = 0
    confusion: Counter[str] = Counter()
    similarities: dict[str, list[float]] = {}
    for case in cases:
        verdict = str(case.get("verdict"))
        similarity = case.get("embedding_similarity")
        if isinstance(similarity, (int, float)) and not isinstance(similarity, bool):
            similarities.setdefault(verdict, []).append(float(similarity))
        rule = case.get("rule") or {}
        if verdict not in ("ALIGNED", "VIOLATED", "UNRELATED"):
            continue
        if not rule.get("prefer_scorable") and not rule.get("avoid_scorable"):
            continue
        if rule.get("avoid_violation"):
            rule_label = "VIOLATED"
        elif rule.get("prefer_hit"):
            rule_label = "ALIGNED"
        else:
            rule_label = "UNRELATED"
        comparable += 1
        agreed += int(rule_label == verdict)
        confusion[f"{rule_label}->{verdict}"] += 1
    by_verdict = {
        verdict: {
            "n": len(values),
            "mean_similarity": round(sum(values) / len(values), 4),
        }
        for verdict, values in sorted(similarities.items())
        if values
    }
    return {
        "comparable_cases": comparable,
        "rule_agreement": round(agreed / comparable, 4) if comparable else None,
        "confusion": dict(confusion),
        "embedding_by_judge_verdict": by_verdict,
        "human_dual_annotation_agreement": None,
        "note": "机器间一致性不能替代双人标注 ≥90% 的采信门槛。",
    }
