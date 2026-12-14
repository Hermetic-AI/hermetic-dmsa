"""组合弃答门的布尔决策与逐题计数；不依赖检索或模型客户端."""

from __future__ import annotations

from typing import Any

from benchmarks.vertical.qa_metrics import aggregate

GATE_NAMES = (
    "saved_answers",
    "model_unknown",
    "coverage_gate",
    "score_gate",
    "coverage_or_model",
    "score_or_model",
    "coverage_and_model",
    "score_and_model",
    "all_or",
)


def ratio(numerator: int, denominator: int) -> float | None:
    """安全比例；分母为零时返回 None."""
    return round(numerator / denominator, 4) if denominator else None


def is_unknown(values: dict[str, Any]) -> bool:
    """首行答案是否显式 UNKNOWN；不看 force_answer 的计分标志."""
    return str(values.get("answer") or "").strip().upper().startswith("UNKNOWN")


def gold_text(row: dict[str, Any]) -> str:
    """取首个 gold 答案，供弃答时重算偏好 UNKNOWN 规则."""
    gold = row.get("gold_answer") or []
    return str(gold[0]) if isinstance(gold, list) and gold else str(gold)


def gate_decisions(
    *, base: bool, coverage: bool, score: bool, unknown: bool
) -> dict[str, bool]:
    """返回各组合是否弃答；base 表示原 run 已有的规则弃答."""
    return {
        "saved_answers": base,
        "model_unknown": base or unknown,
        "coverage_gate": base or coverage,
        "score_gate": base or score,
        "coverage_or_model": base or coverage or unknown,
        "score_or_model": base or score or unknown,
        "coverage_and_model": base or (coverage and unknown),
        "score_and_model": base or (score and unknown),
        "all_or": base or coverage or score or unknown,
    }


def point_metrics(
    rows: list[dict[str, Any]],
    arm: str,
    decisions: dict[str, bool],
    recalls: dict[str, bool],
    originals: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """在统一 QA 指标上补充空回答、实质作答与正确答案损失计数."""
    overall = aggregate(rows, (arm,))["overall"][arm]
    items = [row["arms"][arm] for row in rows]
    empty_miss = unknown_miss = substantive_miss = wrong_substantive = 0
    empty_hit = correct_hit_lost = correct_miss_lost = 0
    abstain_cases = 0
    for row, values in zip(rows, items, strict=True):
        question_id = str(row["question_id"])
        recall = recalls[question_id]
        original = originals[question_id]
        abstained = bool(values.get("abstained"))
        abstain_cases += int(abstained)
        is_empty = not abstained and not str(values.get("answer_raw") or "").strip()
        unknown_answer = not abstained and is_unknown(values)
        substantive = not abstained and not is_empty and not unknown_answer
        if not recall:
            empty_miss += int(is_empty)
            unknown_miss += int(unknown_answer)
            substantive_miss += int(substantive)
            wrong_substantive += int(substantive and not values.get("substring"))
        else:
            empty_hit += int(is_empty)
            correct_hit_lost += int(
                decisions[question_id] and bool(original.get("substring"))
                and not original.get("abstained")
            )
        correct_miss_lost += int(
            decisions[question_id] and bool(original.get("substring"))
            and not original.get("abstained") and not recall
        )
    misses = [question_id for question_id, recall in recalls.items() if not recall]
    result = dict(overall)
    result.setdefault("abstain_precision", None)
    result.setdefault("abstain_recall", None)
    result.setdefault("answer_rate_on_miss", None)
    result.setdefault("wrong_answer_rate_on_miss", None)
    result.setdefault("safe_outcome_rate", None)
    result.setdefault("evidence_miss_cases", len(misses))
    result.update(
        {
            "abstain_cases": abstain_cases,
            "empty_on_miss": empty_miss,
            "empty_on_hit": empty_hit,
            "uncredited_unknown_on_miss": unknown_miss,
            "substantive_answer_on_miss": substantive_miss,
            "substantive_answer_rate_on_miss": ratio(substantive_miss, len(misses)),
            "wrong_substantive_on_miss": wrong_substantive,
            "wrong_substantive_rate_on_miss": ratio(wrong_substantive, len(misses)),
            "correct_answer_on_hit_lost": correct_hit_lost,
            "correct_answer_on_miss_lost": correct_miss_lost,
        }
    )
    return result


def signal_overlap(signals: dict[str, dict[str, bool]]) -> dict[str, Any]:
    """记录模型 UNKNOWN 与检索信号的重叠，防止把 AND 当成独立收益."""
    question_ids = set(signals)
    miss_ids = [qid for qid, item in signals.items() if not item["recall"]]
    return {
        "cases": len(question_ids),
        "miss_cases": len(miss_ids),
        "unknown_cases": sum(item["unknown"] for item in signals.values()),
        "coverage_flag_cases": sum(item["coverage"] for item in signals.values()),
        "score_flag_cases": sum(item["score"] for item in signals.values()),
        "coverage_and_unknown_cases": sum(
            item["coverage"] and item["unknown"] for item in signals.values()
        ),
        "score_and_unknown_cases": sum(
            item["score"] and item["unknown"] for item in signals.values()
        ),
        "on_miss": {
            name: sum(signals[qid][name] for qid in miss_ids)
            for name in ("unknown", "coverage", "score")
        }
        | {
            "coverage_and_unknown": sum(
                signals[qid]["coverage"] and signals[qid]["unknown"] for qid in miss_ids
            ),
            "score_and_unknown": sum(
                signals[qid]["score"] and signals[qid]["unknown"] for qid in miss_ids
            ),
        },
    }
