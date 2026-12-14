"""用人工双标共识校准偏好 embedding 阈值（不调用模型、不调检索）.

输入：
- 两份 JSONL 人工标注（case_id + label），标签来自 judge_audit.VERDICTS；
- preference_judge 结果 JSON，其中每个 case 带 embedding_similarity。

只使用两位标注者达成共识的样本；``ALIGNED`` 为正例，``VIOLATED`` /
``UNRELATED`` 为负例，``ABSTAINED`` 不参与阈值校准。阈值在候选中点里选择
Youden J（TPR-FPR）最大值；同时报告样本数与混淆矩阵。样本不足 10 对正负例
或双人一致率低于 90% 时，``calibrated=False``，不得把阈值写进主结论。
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from benchmarks.vertical.judge_audit import (
    HUMAN_RUBRIC_VERSION,
    _judge_run_metadata,
    agreement,
    load_labels,
)
from dmsa.observability import get_logger, setup_logging

_logger = get_logger("benchmarks.vertical.preference_calibration")
MIN_PER_CLASS = 10


def load_similarities(path: str | Path) -> dict[str, float]:
    """读取 case_id -> embedding 相似度；缺失或非数值样本跳过."""
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    cases = payload.get("cases")
    if not isinstance(cases, list):
        raise ValueError("judge results must contain a cases list")
    values: dict[str, float] = {}
    for case in cases:
        if not isinstance(case, dict) or "case_id" not in case:
            raise ValueError("each case must contain case_id")
        similarity = case.get("embedding_similarity")
        if isinstance(similarity, (int, float)) and not isinstance(similarity, bool):
            values[str(case["case_id"])] = float(similarity)
    return values


def calibrate(
    left: dict[str, str],
    right: dict[str, str],
    similarities: dict[str, float],
    *,
    expected_ids: set[str] | None = None,
) -> dict[str, Any]:
    """在共识样本上搜索最佳阈值，并报告是否满足最低样本量."""
    human = agreement(left, right)
    shared = sorted(set(left) & set(right) & set(similarities))
    consensus = [key for key in shared if left[key] == right[key]]
    positives = [key for key in consensus if left[key] == "ALIGNED"]
    negatives = [key for key in consensus if left[key] in ("VIOLATED", "UNRELATED")]
    if not positives or not negatives:
        return {
            **human,
            "shared_with_similarity": len(shared),
            "consensus_cases": len(consensus),
            "positive_cases": len(positives),
            "negative_cases": len(negatives),
            "best": None,
            "calibrated": False,
            "threshold": None,
            "note": "缺少 ALIGNED 正例或 VIOLATED/UNRELATED 负例，无法校准。",
        }
    candidates = sorted({(similarities[key] + 0.0) for key in positives + negatives})
    thresholds = [*candidates, max(candidates) + 1e-6]
    best: dict[str, Any] | None = None
    for threshold in thresholds:
        tp = sum(similarities[key] >= threshold for key in positives)
        fn = len(positives) - tp
        tn = sum(similarities[key] < threshold for key in negatives)
        fp = len(negatives) - tn
        tpr = tp / len(positives)
        fpr = fp / len(negatives)
        candidate = {
            "threshold": round(threshold, 6),
            "true_positive": tp,
            "false_negative": fn,
            "true_negative": tn,
            "false_positive": fp,
            "tpr": round(tpr, 4),
            "fpr": round(fpr, 4),
            "youden_j": round(tpr - fpr, 4),
        }
        if best is None or candidate["youden_j"] > best["youden_j"]:
            best = candidate
    enough = len(positives) >= MIN_PER_CLASS and len(negatives) >= MIN_PER_CLASS
    expected = expected_ids if expected_ids is not None else set(similarities)
    full_coverage = bool(
        expected
        and set(left) == set(right) == expected
        and set(similarities) <= expected
    )
    calibrated = bool(enough and human["meets_threshold"] and full_coverage and best)
    best_values = best or {}
    return {
        **human,
        "shared_with_similarity": len(shared),
        "consensus_cases": len(consensus),
        "positive_cases": len(positives),
        "negative_cases": len(negatives),
        "min_per_class": MIN_PER_CLASS,
        "full_annotation_coverage": full_coverage,
        "threshold_search": "unique similarity values + max+epsilon; maximize Youden J",
        "best": best,
        "threshold": best_values.get("threshold") if calibrated else None,
        "calibrated": calibrated,
        "adopted_into_primary_metrics": False,
        "note": (
            "阈值已在人工共识样本上拟合；仍需独立验证集确认，且不得用于调检索。"
            if calibrated
            else "双人一致率 <90% 或正负例不足 10；阈值未校准，0.5 仅为描述性切点。"
        ),
    }


def main() -> int:
    """CLI：读取双标与相似度，输出校准报告."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--left", required=True)
    parser.add_argument("--right", required=True)
    parser.add_argument("--judge", required=True, help="含 embedding_similarity 的 judge JSON")
    parser.add_argument("--output", required=True)
    parser.add_argument(
        "--allow-same-file-for-smoke-test",
        action="store_true",
        help="仅用于空标注/流程验证；禁止把同一文件当作两位标注者",
    )
    args = parser.parse_args()
    setup_logging(level="INFO", fmt="text")
    if args.left == args.right and not args.allow_same_file_for_smoke_test:
        parser.error(
            "--left and --right must be independent annotation files; "
            "same-file input is only allowed with --allow-same-file-for-smoke-test"
        )
    from benchmarks.vertical.judge_annotation import (
        annotation_coverage,
        coverage_warning,
        expected_judge_ids,
        read_annotation_rows,
    )

    judge_payload = json.loads(Path(args.judge).read_text(encoding="utf-8"))
    left_rows = read_annotation_rows(args.left)
    right_rows = read_annotation_rows(args.right)
    expected_ids = expected_judge_ids(judge_payload.get("cases") or [])
    coverage = annotation_coverage(left_rows, right_rows, expected_ids)
    result = calibrate(
        load_labels(args.left), load_labels(args.right), load_similarities(args.judge),
        expected_ids=expected_ids,
    )
    result["annotation_coverage"] = coverage
    result["coverage_note"] = coverage_warning(coverage)
    result["human_agreement_on_labeled_subset"] = result["raw_agreement"]
    if not coverage["complete"]:
        result["calibrated"] = False
        result["threshold"] = None
        result["meets_threshold"] = False
        result["raw_agreement"] = None
        result["cohen_kappa"] = None
    result["official_score"] = None
    same_source = args.left == args.right
    result["provenance"] = {
        "left": args.left,
        "right": args.right,
        "judge": args.judge,
        **_judge_run_metadata(args.judge),
        "same_label_source": same_source,
        "human_rubric": HUMAN_RUBRIC_VERSION,
        "smoke_test_only": same_source and args.allow_same_file_for_smoke_test,
    }
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    _logger.info(
        "preference calibration computed",
        calibrated=result["calibrated"],
        threshold=result["threshold"],
        output=str(output),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
