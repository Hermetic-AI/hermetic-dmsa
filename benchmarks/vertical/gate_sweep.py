"""端到端弃答门的**反事实**阈值扫描（不重新调用模型）.

给定一轮含 ``sparse_evidence_dated`` 与 ``sparse_evidence_gated`` 的结果：
门只决定"是否把模型回答替换为 UNKNOWN"，因此同一阈值下的端到端指标可以
从已保存的回答精确重放：

- 未弃答：沿用 dated 臂的回答、substring、F1、耗时与 token；
- 弃答：answer=UNKNOWN、substring=False、F1=0、模型耗时/token 记 0。

这样一次模型运行即可得到 0.3/0.5/0.7/0.9 等多个操作点的
``answer_accuracy``（只在作答样本上）与 ``end_to_end_accuracy``（弃答算错），
以及弃答精确率/召回率、证据未命中时的编造率。

边界：这是**单次模型输出的反事实重放**，不是每阈值重新生成；实测同证据
重复调用的 substring 翻转约 0.6%，报告中须保留该说明。``official_score``
恒为 ``None``。
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from benchmarks.vertical.qa_metrics import aggregate
from benchmarks.vertical.scoring import rule_score
from dmsa.observability import get_logger, setup_logging

_logger = get_logger("benchmarks.vertical.gate_sweep")
DEFAULT_THRESHOLDS = (0.0, 0.3, 0.5, 0.7, 0.9)
SOURCE_ANSWER_ARM = "sparse_evidence_dated"
SOURCE_COVERAGE_ARM = "sparse_evidence_gated"


def apply_threshold(
    item: dict[str, Any],
    *,
    coverage: float,
    threshold: float,
    gold: str = "",
) -> dict[str, Any]:
    """按 coverage 阈值决策，并复用统一的弃答结果转换."""
    no_evidence = int(item.get("evidence_chars") or 0) == 0
    return apply_decision(
        item,
        abstain=no_evidence or coverage < threshold,
        gold=gold,
        threshold=threshold,
    )


def apply_decision(
    item: dict[str, Any],
    *,
    abstain: bool,
    gold: str = "",
    threshold: float | None = None,
) -> dict[str, Any]:
    """把任意门的布尔决策应用到已保存回答；空证据始终弃答.

    弃答时偏好判分也必须改成 UNKNOWN，不能继续沿用被门拦下的原答案；否则
    阈值越高，偏好指标仍冻结在原回答上，会产生误导。embedding/judge 分数
    同时移除，汇总时这些题不再计入已作答的连续相似度样本。
    """
    no_evidence = int(item.get("evidence_chars") or 0) == 0
    abstained = no_evidence or abstain
    if not abstained:
        converted = dict(item)
        converted["abstained"] = False
        if threshold is not None:
            converted["gate_threshold"] = threshold
        return converted
    converted = {
        **item,
        "answer": "UNKNOWN",
        "answer_raw": "",
        "abstained": True,
        "gate_threshold": threshold,
        "seconds": 0.0,
        "prompt_tokens": 0,
        "eval_tokens": 0,
        "substring": False,
        "f1": 0.0,
    }
    if "preference" in item:
        converted["preference"] = {
            "rule": rule_score("UNKNOWN", gold),
            "answer_field": "answer",
            "counterfactual_abstained": True,
        }
    return converted


def sweep_rows(
    rows: list[dict[str, Any]],
    thresholds: tuple[float, ...] = DEFAULT_THRESHOLDS,
    *,
    answer_arm: str = SOURCE_ANSWER_ARM,
    coverage_arm: str = SOURCE_COVERAGE_ARM,
    include_oracle: bool = False,
) -> tuple[list[dict[str, Any]], tuple[str, ...]]:
    """为每题构造各阈值臂；返回新 rows 与臂名列表.

    ``include_oracle`` 额外加入使用 gold 会话标签的完美未命中检测上限。
    该臂明确命名为 NOT_DEPLOYABLE，绝不参与可部署阈值选择。
    """
    names = [f"gate@{threshold:g}" for threshold in thresholds]
    if include_oracle:
        names.append("oracle_gold_miss_NOT_DEPLOYABLE")
    arm_names = tuple(names)
    converted_rows: list[dict[str, Any]] = []
    for row in rows:
        source = row.get("arms", {}).get(answer_arm)
        coverage_item = row.get("arms", {}).get(coverage_arm)
        if source is None or coverage_item is None:
            raise ValueError(f"row {row.get('question_id')} missing {answer_arm} or {coverage_arm}")
        coverage = coverage_item.get("coverage")
        if coverage is None:
            raise ValueError(f"row {row.get('question_id')} has no stored coverage")
        gold_value = row.get("gold_answer") or []
        gold = (
            str(gold_value[0]) if isinstance(gold_value, list) and gold_value else str(gold_value)
        )
        new_row = {key: value for key, value in row.items() if key != "arms"}
        arms = {
            name: apply_threshold(
                source,
                coverage=float(coverage),
                threshold=threshold,
                gold=gold,
            )
            for name, threshold in zip(arm_names[: len(thresholds)], thresholds, strict=True)
        }
        if include_oracle:
            if source.get("evidence_recall") is None:
                raise ValueError(f"row {row.get('question_id')} lacks evidence_recall")
            oracle_coverage = 1.0 if source["evidence_recall"] else 0.0
            arms["oracle_gold_miss_NOT_DEPLOYABLE"] = apply_threshold(
                source, coverage=oracle_coverage, threshold=0.5, gold=gold
            )
        new_row["arms"] = arms
        converted_rows.append(new_row)
    return converted_rows, arm_names


def _cell(value: Any) -> str:
    """渲染单元格；None 显示为 —."""
    if value is None:
        return "—"
    if isinstance(value, float):
        return f"{value:.3f}"
    return str(value)


def markdown(report: dict[str, Any]) -> str:
    """渲染端到端门阈值表."""
    keys = (
        "answered_rate",
        "abstain_rate",
        "answer_accuracy",
        "end_to_end_accuracy",
        "mean_f1",
        "abstain_precision",
        "abstain_recall",
        "answer_rate_on_miss",
        "wrong_answer_rate_on_miss",
        "fabrication_rate_on_miss",
    )
    lines = [
        "# End-to-end gate threshold sweep (counterfactual)",
        "",
        "> 复用同一轮冻结回答：只有门决策随阈值变化；弃答记为未答对。`official_score` 为 null。",
        "",
        "| Threshold | Tasks | " + " | ".join(keys) + " |",
        "|---|---:|" + "---:|" * len(keys),
    ]
    for arm, values in report["metrics"]["overall"].items():
        cells = " | ".join(_cell(values.get(key)) for key in keys)
        lines.append(f"| {arm} | {values['task_count']} | {cells} |")
    return "\n".join(lines) + "\n"


def main() -> int:
    """读取 QA 结果、重放各阈值并落盘."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", required=True)
    parser.add_argument(
        "--thresholds",
        default=",".join(str(item) for item in DEFAULT_THRESHOLDS),
    )
    parser.add_argument("--answer-arm", default=SOURCE_ANSWER_ARM)
    parser.add_argument("--coverage-arm", default=SOURCE_COVERAGE_ARM)
    parser.add_argument(
        "--include-oracle",
        action="store_true",
        help="额外输出 gold-miss 完美检测上限（不可部署，不参与阈值选择）",
    )
    parser.add_argument("--output", default="benchmarks/results/vertical-gate-sweep.json")
    args = parser.parse_args()
    setup_logging(level="INFO", fmt="text")

    thresholds = tuple(float(item) for item in args.thresholds.split(",") if item.strip())
    if not thresholds:
        parser.error("--thresholds must contain at least one number")
    source = json.loads(Path(args.results).read_text(encoding="utf-8"))
    rows, arms = sweep_rows(
        source.get("rows") or [],
        thresholds,
        answer_arm=args.answer_arm,
        coverage_arm=args.coverage_arm,
        include_oracle=args.include_oracle,
    )
    report = {
        "run_metadata": {
            "source_results": str(args.results),
            "source_sha256_note": "复用源结果中的模型回答，不重新生成",
            "thresholds": list(thresholds),
            "answer_arm": args.answer_arm,
            "coverage_arm": args.coverage_arm,
            "oracle_included": args.include_oracle,
            "counterfactual": True,
            "notes": [
                "反事实重放：未弃答的回答与得分沿用源结果；弃答记为 UNKNOWN/答错。",
                "单次生成存在模型噪声；同证据重复调用的 substring 翻转率约 0.6%。",
                "abstain 标签仍是'标准答案会话未进入 top-k'，不是'模型本可答对'。",
                "official_score 为 null：不是任何官方或竞赛成绩。",
            ],
        },
        "official_score": None,
        "metrics": aggregate(rows, arms),
    }
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    output.with_suffix(".md").write_text(markdown(report), encoding="utf-8")
    _logger.info("gate sweep wrote results", json=str(output), thresholds=list(thresholds))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
