"""把检索分数门接到已保存回答上，重放端到端弃答指标.

与 ``gate_sweep`` 一样不重新调用模型：门只决定是否复用原答案或替换为
UNKNOWN。top-1 绝对分数阈值默认取无标签中位数；relative-floor 门复用
DMSA ``score_floor_ratio`` / ``min_evidence`` 口径。阈值不是在答案上选的，
但不同配置的 e2e/安全结果仍是本地代理指标。
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from benchmarks.vertical.errors import VerticalEvalError
from benchmarks.vertical.gate_eval import evidence_recall, load_dump, median_top1
from benchmarks.vertical.gate_sweep import apply_decision
from benchmarks.vertical.qa_metrics import aggregate
from dmsa.memory import SearchPolicy
from dmsa.observability import get_logger, setup_logging

_logger = get_logger("benchmarks.vertical.gate_score_sweep")
SOURCE_ARM = "sparse_evidence"


def score_decisions(
    hits: list[dict[str, Any]],
    *,
    score_threshold: float,
    floor_ratio: float,
    min_evidence: int,
) -> dict[str, bool]:
    """计算 top1、relative-floor 与两者 OR 的弃答决策."""
    scores = [float(hit.get("score", 0.0)) for hit in hits]
    best = max(scores, default=0.0)
    surviving = [
        score
        for index, score in enumerate(scores)
        if index < min_evidence or (best > 0 and score >= best * floor_ratio)
    ]
    top1_abstain = not scores or scores[0] < score_threshold
    floor_abstain = len(surviving) < min_evidence
    return {
        f"top1_score<{score_threshold:.6f}": top1_abstain,
        f"score_floor_survivors<{min_evidence}": floor_abstain,
        "top1_or_floor": top1_abstain or floor_abstain,
    }


def sweep_score_rows(
    qa_rows: list[dict[str, Any]],
    dump_rows: list[dict[str, Any]],
    *,
    score_threshold: float,
    source_arm: str = SOURCE_ARM,
    floor_ratio: float | None = None,
    min_evidence: int | None = None,
) -> tuple[list[dict[str, Any]], tuple[str, ...]]:
    """按 question_id 连接检索 hits 与回答，生成各分数门反事实臂."""
    policy = SearchPolicy()
    ratio = policy.score_floor_ratio if floor_ratio is None else floor_ratio
    min_hits = policy.min_evidence if min_evidence is None else min_evidence
    by_question = {str(row["question_id"]): row for row in dump_rows}
    names = (
        f"top1_score<{score_threshold:.6f}",
        f"score_floor_survivors<{min_hits}",
        "top1_or_floor",
    )
    converted: list[dict[str, Any]] = []
    for row in qa_rows:
        question_id = str(row.get("question_id"))
        source = row.get("arms", {}).get(source_arm)
        dumped = by_question.get(question_id)
        if source is None or dumped is None:
            raise VerticalEvalError(f"row {question_id} missing source answer or retrieval dump")
        recalled = evidence_recall(dumped.get("ranked") or [], dumped.get("gold_session_ids") or [])
        if (
            source.get("evidence_recall") is not None
            and bool(source["evidence_recall"]) != recalled
        ):
            raise VerticalEvalError(f"row {question_id} QA/dump evidence_recall mismatch")
        source["evidence_recall"] = recalled
        gold_value = row.get("gold_answer") or []
        gold = (
            str(gold_value[0]) if isinstance(gold_value, list) and gold_value else str(gold_value)
        )
        decisions = score_decisions(
            dumped.get("hits") or [],
            score_threshold=score_threshold,
            floor_ratio=ratio,
            min_evidence=min_hits,
        )
        new_row = {key: value for key, value in row.items() if key != "arms"}
        new_row["arms"] = {
            name: apply_decision(source, abstain=decisions[name], gold=gold) for name in names
        }
        converted.append(new_row)
    return converted, names


def qa_rows_for_source(qa: dict[str, Any], source_arm: str) -> list[dict[str, Any]]:
    """兼容 v2 顶层 rows 与 replay runs；多模型匹配时拒绝猜测."""
    rows = qa.get("rows")
    if isinstance(rows, list) and rows:
        return [row for row in rows if isinstance(row, dict)]
    candidates: list[list[dict[str, Any]]] = []
    for run in qa.get("runs", []):
        overall = run.get("metrics", {}).get("overall", {})
        if source_arm in overall:
            candidates.append([row for row in run.get("rows", []) if isinstance(row, dict)])
    if len(candidates) != 1 or not candidates[0]:
        raise VerticalEvalError(f"expected exactly one non-empty QA run containing {source_arm}")
    return candidates[0]


def main() -> int:
    """读取 QA 与 sparse hits，输出分数门端到端反事实报告."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--qa-results", required=True)
    parser.add_argument("--hits-dump", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--source-arm", default=SOURCE_ARM)
    parser.add_argument("--dump-arm", default="sparse")
    parser.add_argument("--score-threshold", type=float, default=None)
    args = parser.parse_args()
    setup_logging(level="INFO", fmt="text")
    qa = json.loads(Path(args.qa_results).read_text(encoding="utf-8"))
    dump = [row for row in load_dump(args.hits_dump) if row.get("arm") == args.dump_arm]
    threshold = args.score_threshold if args.score_threshold is not None else median_top1(dump)
    rows, arms = sweep_score_rows(
        qa_rows_for_source(qa, args.source_arm),
        dump,
        score_threshold=threshold,
        source_arm=args.source_arm,
    )
    report = {
        "run_metadata": {
            "qa_results": str(args.qa_results),
            "hits_dump": str(args.hits_dump),
            "source_arm": args.source_arm,
            "dump_arm": args.dump_arm,
            "score_threshold": round(threshold, 6),
            "score_threshold_source": (
                "cli" if args.score_threshold is not None else "median_top1(无标签)"
            ),
            "counterfactual": True,
            "official_score": None,
        },
        "official_score": None,
        "metrics": aggregate(rows, arms),
    }
    if not rows:
        raise VerticalEvalError("no QA rows selected for score gate sweep")
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    _logger.info("score gate sweep written", json=str(output), threshold=threshold)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
