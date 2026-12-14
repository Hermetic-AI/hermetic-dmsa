"""离线评估弃答门：只用检索命中转储，不调用任何模型.

标签口径：``should_abstain`` = 该题的标准答案会话没有进入 top-k（证据未命中）。
因此可以在不花钱、不占 GPU 的前提下比较不同门（覆盖度门 / 命中数门 / 组合门）。

用法::

    .venv/Scripts/python.exe -m benchmarks.vertical.cli --arms sparse --top-ks 1,5 \
        --dump-hits benchmarks/results/vertical-hits.jsonl \
        --output benchmarks/results/vertical-longmemeval-retrieval-scores.json

    .venv/Scripts/python.exe -m benchmarks.vertical.gate_eval \
        --dump benchmarks/results/vertical-hits.jsonl \
        --output benchmarks/results/vertical-gate-eval.json

边界声明：这是**门的行为评估**，不是端到端成绩；``official_score`` 恒为 ``None``。
"""

from __future__ import annotations

import argparse
import json
import statistics
from pathlib import Path
from typing import Any

from benchmarks.vertical.gate import (
    DEFAULT_MIN_COVERAGE,
    DEFAULT_MIN_HITS,
    evidence_coverage,
    should_abstain_by_hits,
)
from dmsa.memory import SearchPolicy
from dmsa.observability import get_logger, setup_logging

_logger = get_logger("benchmarks.vertical.gate_eval")


def load_dump(path: str | Path) -> list[dict[str, Any]]:
    """读取命中转储 JSONL，跳过空行."""
    lines = Path(path).read_text(encoding="utf-8-sig").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def evidence_recall(ranked: list[str], gold_session_ids: list[str]) -> bool:
    """标准答案会话是否进入 top-k."""
    return bool({str(item) for item in ranked} & {str(item) for item in gold_session_ids})


def evidence_text(hits: list[dict[str, Any]]) -> str:
    """把命中拼成与问答侧同形的证据文本."""
    return "\n\n".join(
        f"[evidence {index}]\n{str(hit.get('content', '')).strip()}"
        for index, hit in enumerate(hits, start=1)
    )


def _ratio(numerator: int, denominator: int) -> float | None:
    """安全比例；分母为 0 时返回 None."""
    return round(numerator / denominator, 4) if denominator else None


def top1_scores(rows: list[dict[str, Any]]) -> list[float]:
    """每题 top-1 命中分数；无命中记 0."""
    scores: list[float] = []
    for row in rows:
        hits = row.get("hits") or []
        scores.append(float(hits[0].get("score", 0.0)) if hits else 0.0)
    return scores


def median_top1(rows: list[dict[str, Any]]) -> float:
    """全量 top-1 分数的中位数（无标签的自监督阈值）."""
    scores = top1_scores(rows)
    return float(statistics.median(scores)) if scores else 0.0


def evaluate(decisions: list[tuple[bool, bool]]) -> dict[str, Any]:
    """对 ``(是否弃答, 是否应当弃答)`` 列表计算弃答指标."""
    total = len(decisions)
    abstained = [item for item in decisions if item[0]]
    should = [item for item in decisions if item[1]]
    correct = [item for item in decisions if item[0] and item[1]]
    answered_on_miss = [item for item in decisions if item[1] and not item[0]]
    return {
        "cases": total,
        "abstain_rate": _ratio(len(abstained), total),
        "abstain_precision": _ratio(len(correct), len(abstained)),
        "abstain_recall": _ratio(len(correct), len(should)),
        # 离线门转储没有模型答案，无法判断“作答错误”；这里只能计算
        # answer_rate_on_miss（未命中仍作答），不能把它称为编造率。
        "answer_rate_on_miss": _ratio(len(answered_on_miss), len(should)),
        "fabrication_rate_on_miss": None,
        "fabrication_metric_status": "unavailable_without_answers",
        "should_abstain_cases": len(should),
    }


def variants(
    rows: list[dict[str, Any]],
    *,
    min_coverage: float = DEFAULT_MIN_COVERAGE,
    min_hits: int = DEFAULT_MIN_HITS,
    score_threshold: float | None = None,
    coverage_sweep: list[float] | None = None,
) -> dict[str, dict[str, Any]]:
    """对每个门变体计算指标.

    ``score_threshold`` 给定时额外评估"top-1 分数低于阈值即弃答"。阈值建议取
    全量 top-1 分数的中位数（无标签自监督），避免在公开答案上调参。
    ``coverage_sweep`` 给定时对覆盖度门做阈值敏感性扫描（只作权衡参考，
    不改变默认阈值）。
    """
    thresholds = [min_coverage, *(coverage_sweep or [])]
    coverage_decisions: dict[float, list[tuple[bool, bool]]] = {
        threshold: [] for threshold in thresholds
    }
    hits_decisions: list[tuple[bool, bool]] = []
    floor_decisions: list[tuple[bool, bool]] = []
    oracle_decisions: list[tuple[bool, bool]] = []
    either_decisions: list[tuple[bool, bool]] = []
    both_decisions: list[tuple[bool, bool]] = []
    score_decisions: list[tuple[bool, bool]] = []
    for row in rows:
        hits = row.get("hits") or []
        text = evidence_text(hits)
        coverage = evidence_coverage(str(row.get("question", "")), text)
        by_hits, _ = should_abstain_by_hits(hits, min_hits=min_hits)
        should = not evidence_recall(row.get("ranked") or [], row.get("gold_session_ids") or [])
        scores = [float(hit.get("score", 0.0)) for hit in hits]
        best_score = max(scores, default=0.0)
        floor = SearchPolicy().score_floor_ratio
        # 与 packing.select_evidence 相同：先保留前 min_evidence 条，之后
        # 低于 best*score_floor_ratio 的尾部被截断。这里评估"截断后存活条数"。
        surviving = [
            score
            for index, score in enumerate(scores)
            if index < min_hits or (best_score > 0 and score >= best_score * floor)
        ]
        floor_decisions.append((len(surviving) < min_hits, should))
        # ORACLE：直接使用 gold 会话标签，只用于估计"完美未命中检测"的上限，
        # 生产 Agent 无法获得该标签，绝不能作为可部署门或主成绩。
        oracle_decisions.append((should, should))
        for threshold in thresholds:
            coverage_decisions[threshold].append((coverage < threshold or not hits, should))
        by_coverage = coverage_decisions[min_coverage][-1][0]
        hits_decisions.append((by_hits, should))
        either_decisions.append((by_coverage or by_hits, should))
        both_decisions.append((by_coverage and by_hits, should))
        if score_threshold is not None:
            top1 = float(hits[0].get("score", 0.0)) if hits else 0.0
            score_decisions.append((top1 < score_threshold, should))
    result = {
        f"coverage<{threshold}": evaluate(decisions)
        for threshold, decisions in coverage_decisions.items()
    }
    result[f"hits<{min_hits}"] = evaluate(hits_decisions)
    result[f"score_floor_survivors<{min_hits}"] = evaluate(floor_decisions)
    result["oracle_gold_miss_NOT_DEPLOYABLE"] = evaluate(oracle_decisions)
    result["coverage_or_hits"] = evaluate(either_decisions)
    result["coverage_and_hits"] = evaluate(both_decisions)
    if score_threshold is not None:
        result[f"top1_score<{score_threshold:.6f}"] = evaluate(score_decisions)
    return result


def main() -> int:
    """解析参数并输出各门变体的弃答指标."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dump", required=True, help="benchmarks.vertical.cli --dump-hits 的输出")
    parser.add_argument("--arm", default=None, help="只评估指定检索臂，如 sparse 或 hybrid")
    parser.add_argument("--min-coverage", type=float, default=DEFAULT_MIN_COVERAGE)
    parser.add_argument("--min-hits", type=int, default=DEFAULT_MIN_HITS)
    parser.add_argument(
        "--score-threshold",
        type=float,
        default=None,
        help="top-1 分数阈值；缺省取全量中位数（无标签）",
    )
    parser.add_argument(
        "--coverage-sweep",
        default=None,
        help="逗号分隔的覆盖度阈值，用于敏感性扫描（不改默认阈值）",
    )
    parser.add_argument("--output", default="benchmarks/results/vertical-gate-eval.json")
    args = parser.parse_args()
    setup_logging(level="INFO", fmt="text")

    rows = load_dump(args.dump)
    if args.arm:
        rows = [row for row in rows if row.get("arm") == args.arm]
    if not rows:
        parser.error("dump has no rows")
    threshold = args.score_threshold if args.score_threshold is not None else median_top1(rows)
    sweep: list[float] | None = None
    if args.coverage_sweep:
        try:
            sweep = [float(item) for item in args.coverage_sweep.split(",") if item.strip()]
        except ValueError:
            parser.error("--coverage-sweep must be comma-separated numbers")
    result = variants(
        rows,
        min_coverage=args.min_coverage,
        min_hits=args.min_hits,
        score_threshold=threshold,
        coverage_sweep=sweep,
    )
    report = {
        "run_metadata": {
            "dump": str(args.dump),
            "arm_filter": args.arm,
            "rows": len(rows),
            "min_coverage": args.min_coverage,
            "min_hits": args.min_hits,
            "score_threshold": round(threshold, 6),
            "score_threshold_source": (
                "cli" if args.score_threshold is not None else "median_top1(无标签)"
            ),
            "coverage_sweep": sweep,
            "notes": [
                "标签口径：标准答案会话未进入 top-k 即视为应当弃答。",
                "min_hits 取 DMSA 检索策略的 min_evidence，未在公开答案上调参。",
                "score_threshold 默认取全量 top-1 分数中位数，属于无标签自监督阈值。",
                "这是门的行为评估，不是端到端成绩；official_score 为 null。",
            ],
        },
        "official_score": None,
        "variants": result,
    }
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for variant, values in result.items():
        _logger.info(
            "gate variant",
            variant=variant,
            abstain_rate=values["abstain_rate"],
            precision=values["abstain_precision"],
            recall=values["abstain_recall"],
            answer_on_miss=values["answer_rate_on_miss"],
        )
    _logger.info("gate eval wrote results", json=str(output))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
