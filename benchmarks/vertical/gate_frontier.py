"""穷举 top-1 分数门前沿，量化“未命中错误降为 0”的真实代价.

与只报告少数阈值的 ``gate_score_sweep`` 不同，本模块检查每个可改变决策的
观测分数，记录 e2e、safe outcome、未命中作答/错误和误弃。阈值前沿使用了
公开答案标签，只能作事后诊断，不能据此选择并宣称一个可部署阈值。

两种 oracle 均不可部署：``all_miss`` 知道 gold-session 未命中；
``wrong_on_miss_only`` 还知道哪个答案 substring 错误，只用于分离
“检索相关性识别”与“答案正确性识别”的理论上界。
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from typing import Any

from benchmarks.vertical.errors import VerticalEvalError
from benchmarks.vertical.gate_eval import evidence_recall, load_dump
from benchmarks.vertical.gate_score_sweep import qa_rows_for_source
from dmsa.observability import get_logger, setup_logging

_logger = get_logger("benchmarks.vertical.gate_frontier")


def _ratio(numerator: int, denominator: int) -> float | None:
    """安全比例，分母为零时返回 None."""
    return round(numerator / denominator, 4) if denominator else None


def _point(items: list[dict[str, Any]], threshold: float | None) -> dict[str, Any]:
    """计算一个 top-1 阈值点；``None`` 表示不增加任何分数门."""
    active = [
        item for item in items
        if item["base_abstained"] or (threshold is not None and item["score"] < threshold)
    ]
    active_ids = {item["question_id"] for item in active}
    answered = [item for item in items if item["question_id"] not in active_ids]
    misses = [item for item in items if not item["recall"]]
    hits = [item for item in items if item["recall"]]
    answered_miss = [item for item in answered if not item["recall"]]
    correct_kept = [item for item in answered if item["correct"]]
    correct_on_hit_lost = [item for item in active if item["recall"] and item["correct"]]
    correct_on_miss_lost = [item for item in active if not item["recall"] and item["correct"]]
    correct_abstain_miss = [item for item in active if not item["recall"]]
    wrong_on_miss = [item for item in answered_miss if not item["correct"]]
    count = len(items)
    return {
        "threshold": threshold,
        "cases": count,
        "abstain_cases": len(active),
        "abstain_rate": _ratio(len(active), count),
        "end_to_end_accuracy": _ratio(len(correct_kept), count),
        "safe_outcome_rate": _ratio(len(correct_kept) + len(correct_abstain_miss), count),
        "answer_rate_on_miss": _ratio(len(answered_miss), len(misses)),
        "wrong_answer_rate_on_miss": _ratio(len(wrong_on_miss), len(misses)),
        "abstain_precision": _ratio(len(correct_abstain_miss), len(active)),
        "abstain_recall": _ratio(len(correct_abstain_miss), len(misses)),
        "false_abstain_on_hit": sum(1 for item in active if item["recall"]),
        "correct_answer_on_hit_lost": len(correct_on_hit_lost),
        "correct_answer_on_miss_lost": len(correct_on_miss_lost),
        "correct_abstain_on_miss": len(correct_abstain_miss),
        "answered_on_miss": len(answered_miss),
        "wrong_on_miss": len(wrong_on_miss),
        "evidence_miss_cases": len(misses),
        "evidence_hit_cases": len(hits),
    }


def _oracle(items: list[dict[str, Any]], mode: str) -> dict[str, Any]:
    """计算两种不可部署 oracle 的计数与比率."""
    misses = [item for item in items if not item["recall"]]
    blocked = [
        item for item in misses
        if mode == "all_miss" or (mode == "wrong_on_miss_only" and not item["correct"])
    ]
    blocked_ids = {item["question_id"] for item in blocked}
    answered = [item for item in items if item["question_id"] not in blocked_ids]
    correct_kept = sum(1 for item in answered if item["correct"])
    count = len(items)
    return {
        "mode": mode,
        "deployable": False,
        "blocked_cases": len(blocked),
        "end_to_end_accuracy": _ratio(correct_kept, count),
        "safe_outcome_rate": _ratio(correct_kept + len(blocked), count),
        "answer_rate_on_miss": _ratio(
            sum(1 for item in answered if not item["recall"]), len(misses)
        ),
        "wrong_answer_rate_on_miss": 0.0 if misses else None,
        "note": (
            "知道 gold-session 未命中" if mode == "all_miss"
            else "还知道 substring 错误，只拦截未命中且答错者；不是检索门"
        ),
    }


def build_frontier(
    qa_rows: list[dict[str, Any]],
    dump_rows: list[dict[str, Any]],
    *,
    source_arm: str,
) -> dict[str, Any]:
    """连接答案与检索标签，穷举所有阈值切换点并选出关键诊断点."""
    by_question = {str(row["question_id"]): row for row in dump_rows}
    items: list[dict[str, Any]] = []
    for row in qa_rows:
        question_id = str(row.get("question_id"))
        answer = row.get("arms", {}).get(source_arm)
        dumped = by_question.get(question_id)
        if answer is None or dumped is None:
            raise VerticalEvalError(f"row {question_id} missing answer or retrieval dump")
        recall = evidence_recall(
            dumped.get("ranked") or [], dumped.get("gold_session_ids") or []
        )
        if answer.get("evidence_recall") is not None and bool(answer["evidence_recall"]) != recall:
            raise VerticalEvalError(f"row {question_id} QA/dump evidence_recall mismatch")
        hits = dumped.get("hits") or []
        score = float(hits[0].get("score", 0.0)) if hits else 0.0
        items.append(
            {
                "question_id": question_id,
                "score": score,
                "recall": recall,
                "correct": bool(answer.get("substring")) and not answer.get("abstained"),
                "base_abstained": bool(answer.get("abstained")),
            }
        )
    if not items:
        raise VerticalEvalError("gate frontier requires non-empty QA rows")
    scores = sorted({item["score"] for item in items})
    thresholds = [math.nextafter(score, math.inf) for score in scores]
    points = [_point(items, None), *(_point(items, value) for value in thresholds)]
    zero_wrong = next(
        (point for point in points if point["wrong_on_miss"] == 0), None
    )
    zero_answer = next(
        (point for point in points if point["answered_on_miss"] == 0), None
    )
    best_safe = max(
        points,
        key=lambda point: (
            float(point["safe_outcome_rate"] or 0.0),
            -int(point["abstain_cases"]),
            -float(point["threshold"] or 0.0),
        ),
    )
    return {
        "cases": len(items),
        "source_arm": source_arm,
        "threshold_rule": "abstain when top1_score < threshold; every observed score boundary",
        "selection_warning": "使用公开答案事后扫描，只能作前沿诊断，不能据此宣称可部署阈值。",
        "baseline": points[0],
        "first_zero_wrong_on_miss": zero_wrong,
        "first_zero_answer_on_miss": zero_answer,
        "max_safe_outcome": best_safe,
        "oracle_all_miss_NOT_DEPLOYABLE": _oracle(items, "all_miss"),
        "oracle_wrong_on_miss_only_NOT_DEPLOYABLE": _oracle(items, "wrong_on_miss_only"),
        "points": points,
        "official_score": None,
    }


def main() -> int:
    """读取 QA 与 hits dump，输出完整分数门前沿 JSON."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--qa-results", required=True)
    parser.add_argument("--hits-dump", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--source-arm", default="sparse_evidence")
    parser.add_argument("--dump-arm", default="sparse")
    args = parser.parse_args()
    setup_logging(level="INFO", fmt="text")
    qa = json.loads(Path(args.qa_results).read_text(encoding="utf-8"))
    dump = [row for row in load_dump(args.hits_dump) if row.get("arm") == args.dump_arm]
    report = {
        "run_metadata": {
            "qa_results": str(args.qa_results),
            "hits_dump": str(args.hits_dump),
            "source_arm": args.source_arm,
            "dump_arm": args.dump_arm,
            "official_score": None,
        },
        "official_score": None,
        **build_frontier(
            qa_rows_for_source(qa, args.source_arm), dump, source_arm=args.source_arm
        ),
    }
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    _logger.info("gate frontier written", json=str(output), points=len(report["points"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
