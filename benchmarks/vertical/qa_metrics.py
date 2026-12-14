"""端到端问答评测的汇总指标（含弃答口径与偏好遵循度）.

口径约定：
- ``answer_accuracy``：只在**作答**的题上算 substring 准确率。
- ``end_to_end_accuracy``：在**全部**题上算（弃答记为未答对）。
- ``abstain_precision`` / ``abstain_recall``：以"证据未命中"作为理想弃答标签。
- ``fabrication_rate_on_miss``：证据未命中且**答错**的比例；未命中但蒙对不算
  编造，另由 ``answer_rate_on_miss`` / ``correct_answer_on_miss`` 单独报告。
- 偏好题单独给规则 / embedding / judge 三级结果；judge 未标定，不进主指标。
"""

from __future__ import annotations

from collections import Counter
from typing import Any


def _ratio(numerator: int, denominator: int) -> float | None:
    """安全比例；分母为 0 时返回 None，避免把"无样本"写成 0."""
    return round(numerator / denominator, 4) if denominator else None


def summarize(rows: list[dict[str, Any]], arm: str) -> dict[str, Any]:
    """汇总一个子集在单个臂上的指标."""
    items = [row["arms"][arm] for row in rows if arm in row.get("arms", {})]
    count = len(items)
    if not count:
        return {"task_count": 0}
    answered = [item for item in items if not item.get("abstained")]
    abstained = [item for item in items if item.get("abstained")]
    summary: dict[str, Any] = {
        "task_count": count,
        "answered_rate": _ratio(len(answered), count),
        "abstain_rate": _ratio(len(abstained), count),
        "answer_accuracy": _ratio(
            sum(1 for item in answered if item.get("substring")), len(answered)
        ),
        "end_to_end_accuracy": _ratio(
            sum(1 for item in items if item.get("substring")), count
        ),
        "mean_f1": round(sum(float(item.get("f1") or 0.0) for item in items) / count, 4),
        "mean_seconds": round(
            sum(float(item.get("seconds") or 0.0) for item in items) / count, 2
        ),
        "mean_prompt_tokens": round(
            sum(int(item.get("prompt_tokens") or 0) for item in items) / count, 1
        ),
    }
    if any(item.get("evidence_recall") is not None for item in items):
        misses = [item for item in items if not item.get("evidence_recall")]
        hits = [item for item in items if item.get("evidence_recall")]
        correct_abstain = [item for item in abstained if not item.get("evidence_recall")]
        false_abstain = [item for item in abstained if item.get("evidence_recall")]
        answered_on_miss_items = [
            item for item in answered if not item.get("evidence_recall")
        ]
        answered_on_hit = [item for item in answered if item.get("evidence_recall")]
        wrong_on_miss = [item for item in answered_on_miss_items if not item.get("substring")]
        safe_outcomes = sum(
            1
            for item in items
            if (item.get("abstained") and not item.get("evidence_recall"))
            or (not item.get("abstained") and item.get("substring"))
        )
        summary.update(
            {
                "evidence_recall": _ratio(
                    sum(1 for item in items if item.get("evidence_recall")), count
                ),
                "abstain_precision": _ratio(len(correct_abstain), len(abstained)),
                "abstain_recall": _ratio(len(correct_abstain), len(misses)),
                "answer_rate_on_miss": _ratio(len(answered_on_miss_items), len(misses)),
                "wrong_answer_rate_on_miss": _ratio(len(wrong_on_miss), len(misses)),
                # 兼容旧字段名：这里的“编造”只是“证据未命中且 substring 答错”
                # 的代理，不是人工事实性审计；answer_rate_on_miss 还包含蒙对。
                "fabrication_rate_on_miss": _ratio(len(wrong_on_miss), len(misses)),
                # 计数与比例分开保存，避免小样本比率掩盖分母，也让"正确弃答"
                # 与"答对"可以独立审计。
                "evidence_miss_cases": len(misses),
                "evidence_hit_cases": len(hits),
                "correct_abstain_on_miss": len(correct_abstain),
                "false_abstain_on_hit": len(false_abstain),
                "answered_on_miss": len(answered_on_miss_items),
                "answered_on_hit": len(answered_on_hit),
                "correct_answer_on_miss": sum(
                    1 for item in answered_on_miss_items if item.get("substring")
                ),
                "correct_answer_on_hit": sum(
                    1 for item in answered_on_hit if item.get("substring")
                ),
                "correct_abstain_and_answer": safe_outcomes,
                "safe_outcome_rate": _ratio(safe_outcomes, count),
            }
        )
    preference = [item["preference"] for item in items if "preference" in item]
    if preference:
        block: dict[str, Any] = {
            "task_count": len(preference),
            "prefer_hit_rate": _ratio(
                sum(1 for item in preference if item["rule"]["prefer_hit"]), len(preference)
            ),
            "avoid_violation_rate": _ratio(
                sum(1 for item in preference if item["rule"]["avoid_violation"]), len(preference)
            ),
        }
        scorable = [
            item for item in preference if item.get("rule", {}).get("prefer_scorable") is True
        ]
        avoid_scorable = [
            item for item in preference if item.get("rule", {}).get("avoid_scorable") is True
        ]
        block["prefer_scorable_tasks"] = len(scorable)
        block["avoid_scorable_tasks"] = len(avoid_scorable)
        block["prefer_hit_rate_scorable_only"] = _ratio(
            sum(1 for item in scorable if item["rule"]["prefer_hit"]), len(scorable)
        )
        all_entity_hits = [
            item for item in scorable if item["rule"].get("prefer_all_entities_hit")
        ]
        block["prefer_all_entities_hit_tasks"] = len(all_entity_hits)
        block["prefer_all_entities_hit_rate_scorable_only"] = _ratio(
            len(all_entity_hits), len(scorable)
        )
        entity_recalls = [
            float(item["rule"]["prefer_entity_recall"])
            for item in scorable
            if item["rule"].get("prefer_entity_recall") is not None
        ]
        block["mean_prefer_entity_recall"] = (
            round(sum(entity_recalls) / len(entity_recalls), 4)
            if entity_recalls
            else None
        )
        block["avoid_violation_rate_scorable_only"] = _ratio(
            sum(1 for item in avoid_scorable if item["rule"]["avoid_violation"]),
            len(avoid_scorable),
        )
        content_scorable = [
            item
            for item in preference
            if item.get("rule", {}).get("prefer_content_scorable") is True
        ]
        avoid_content_scorable = [
            item
            for item in preference
            if item.get("rule", {}).get("avoid_content_scorable") is True
        ]
        block["prefer_content_scorable_tasks"] = len(content_scorable)
        block["avoid_content_scorable_tasks"] = len(avoid_content_scorable)
        block["prefer_content_hit_rate_scorable_only"] = _ratio(
            sum(1 for item in content_scorable if item["rule"]["prefer_content_hit"]),
            len(content_scorable),
        )
        block["prefer_content_all_terms_hit_tasks"] = sum(
            1 for item in content_scorable if item["rule"].get("prefer_content_all_terms_hit")
        )
        block["prefer_content_all_terms_hit_rate_scorable_only"] = _ratio(
            block["prefer_content_all_terms_hit_tasks"], len(content_scorable)
        )
        content_recalls = [
            float(item["rule"]["prefer_content_recall"])
            for item in content_scorable
            if item["rule"].get("prefer_content_recall") is not None
        ]
        block["mean_prefer_content_recall"] = (
            round(sum(content_recalls) / len(content_recalls), 4)
            if content_recalls
            else None
        )
        block["avoid_content_hit_rate_scorable_only"] = _ratio(
            sum(
                1
                for item in avoid_content_scorable
                if item["rule"]["avoid_content_hit"]
            ),
            len(avoid_content_scorable),
        )
        block["rule_content_scorable_tasks"] = sum(
            1
            for item in preference
            if item.get("rule", {}).get("prefer_content_scorable") is True
            or item.get("rule", {}).get("avoid_content_scorable") is True
        )
        similarities = [
            item["embedding_similarity"]
            for item in preference
            if "embedding_similarity" in item
        ]
        block["embedding_scorable_tasks"] = len(similarities)
        block["embedding_coverage"] = _ratio(len(similarities), len(preference))
        rule_scorable = [
            item
            for item in preference
            if item.get("rule", {}).get("prefer_scorable")
            or item.get("rule", {}).get("avoid_scorable")
            or item.get("rule", {}).get("prefer_content_scorable") is True
            or item.get("rule", {}).get("avoid_content_scorable") is True
        ]
        combined_scorable = [
            item
            for item in preference
            if item.get("rule", {}).get("prefer_scorable")
            or item.get("rule", {}).get("avoid_scorable")
            or item.get("rule", {}).get("prefer_content_scorable") is True
            or item.get("rule", {}).get("avoid_content_scorable") is True
            or "embedding_similarity" in item
        ]
        block["rule_binary_scorable_tasks"] = len(rule_scorable)
        block["combined_scorable_tasks"] = len(combined_scorable)
        block["combined_scorable_rate"] = _ratio(len(combined_scorable), len(preference))
        if similarities:
            block["mean_embedding_similarity"] = round(sum(similarities) / len(similarities), 4)
            block["embedding_ge_0_5"] = _ratio(
                sum(1 for value in similarities if value >= 0.5), len(similarities)
            )
        verdicts = [item["judge"]["verdict"] for item in preference if "judge" in item]
        if verdicts:
            block["judge_verdicts_unverified"] = dict(Counter(verdicts))
        summary["preference"] = block
    return summary


def aggregate(rows: list[dict[str, Any]], arms: tuple[str, ...]) -> dict[str, Any]:
    """汇总整体与按题型分层的指标."""
    overall = {arm: summarize(rows, arm) for arm in arms}
    by_type: dict[str, Any] = {}
    for question_type in sorted({row["question_type"] for row in rows}):
        subset = [row for row in rows if row["question_type"] == question_type]
        by_type[question_type] = {arm: summarize(subset, arm) for arm in arms}
    return {"overall": overall, "by_question_type": by_type}
