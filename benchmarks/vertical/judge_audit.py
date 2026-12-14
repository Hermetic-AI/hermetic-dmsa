"""LLM judge 的一致率审计：导出待标注样本 + 计算双人一致率.

纪律要求：judge 结果只有在**双人一致率 ≥ 90%** 时才可采信，因此必须留下
可复核的标注与一致率记录。本模块只做导出与统计，不调用模型。

用法::

    # 从结果 JSON 导出偏好题待标注样本
    .venv/Scripts/python.exe -m benchmarks.vertical.judge_audit export \
        --results benchmarks/results/vertical-longmemeval-qa-v2.json \
        --output benchmarks/results/vertical-judge-cases.jsonl

    # 两份人工标注算一致率与 Cohen's kappa
    .venv/Scripts/python.exe -m benchmarks.vertical.judge_audit agreement \
        --left annotator_a.jsonl --right annotator_b.jsonl
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path
from typing import Any

from dmsa.observability import get_logger, setup_logging

_logger = get_logger("benchmarks.vertical.judge_audit")
VERDICTS = ("ALIGNED", "VIOLATED", "UNRELATED", "ABSTAINED")
MIN_AGREEMENT = 0.9
HUMAN_RUBRIC_VERSION = "preference-human-v1-confirmed-2026-12-07"


def export_cases(results_path: str | Path, output_path: str | Path) -> int:
    """从问答结果 JSON 导出偏好题待标注样本，返回导出条数."""
    report = json.loads(Path(results_path).read_text(encoding="utf-8"))
    cases: list[dict[str, Any]] = []
    for row in report.get("rows", []):
        if row.get("question_type") != "single-session-preference":
            continue
        gold = row.get("gold_answer")
        gold_text = gold[0] if isinstance(gold, list) and gold else str(gold)
        for arm, values in row.get("arms", {}).items():
            # 与偏好判分口径一致：作答样本导出完整 answer_raw，弃答导出 UNKNOWN。
            answer = values.get("answer") if values.get("abstained") else None
            if answer is None:
                answer = values.get("answer_raw", values.get("answer", ""))
            cases.append(
                {
                    "case_id": f"{row['question_id']}::{arm}",
                    "question": row.get("question", ""),
                    "gold": gold_text,
                    "answer": answer,
                    "label": "",
                }
            )
    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        "".join(json.dumps(case, ensure_ascii=False) + "\n" for case in cases), encoding="utf-8"
    )
    return len(cases)


def load_labels(path: str | Path) -> dict[str, str]:
    """读取已标注样本；空 label 跳过，BOM 与非法标签按统一预检处理."""
    from benchmarks.vertical.judge_annotation import read_annotation_rows

    labels: dict[str, str] = {}
    for item in read_annotation_rows(path):
        case_id = str(item["case_id"])
        if case_id in labels:
            raise ValueError(f"duplicates case_id: {case_id}")
        label = str(item["label"]).strip().upper()
        if label:
            labels[case_id] = label
    return labels


def agreement(left: dict[str, str], right: dict[str, str]) -> dict[str, Any]:
    """计算两份标注的原始一致率、Cohen's kappa 与分歧样本."""
    shared = sorted(set(left) & set(right))
    if not shared:
        return {
            "shared_cases": 0,
            "raw_agreement": None,
            "cohen_kappa": None,
            "confusion": {},
            "disagreements": [],
            "meets_threshold": False,
        }
    matches = sum(1 for key in shared if left[key] == right[key])
    raw = matches / len(shared)
    left_counts = Counter(left[key] for key in shared)
    right_counts = Counter(right[key] for key in shared)
    expected = sum(left_counts[label] * right_counts[label] for label in set(left_counts)) / (
        len(shared) ** 2
    )
    kappa = None if expected >= 1.0 else round((raw - expected) / (1 - expected), 4)
    confusion = Counter(f"{left[key]}->{right[key]}" for key in shared)
    disagreements = [
        {"case_id": key, "left": left[key], "right": right[key]}
        for key in shared
        if left[key] != right[key]
    ]
    return {
        "shared_cases": len(shared),
        "raw_agreement": round(raw, 4),
        "cohen_kappa": kappa,
        "confusion": dict(confusion),
        "disagreements": disagreements,
        "meets_threshold": raw >= MIN_AGREEMENT,
    }


def evaluate_judge(
    left: dict[str, str],
    right: dict[str, str],
    judged: dict[str, str],
    *,
    expected_ids: set[str] | None = None,
) -> dict[str, Any]:
    """评估 judge 是否可采信.

    门槛有两道：两位标注者的原始一致率必须 ≥90%；在两人达成共识的样本上，
    judge 与共识标签的一致率也必须 ≥90%。分歧样本不进入 judge 准确率分母，
    但仍计入双人一致率。任一条件不满足都返回 ``verified=False``。
    """
    human = agreement(left, right)
    shared = sorted(set(left) & set(right) & set(judged))
    consensus = [key for key in shared if left[key] == right[key]]
    matches = sum(1 for key in consensus if judged[key] == left[key])
    judge_accuracy = round(matches / len(consensus), 4) if consensus else None
    expected = expected_ids if expected_ids is not None else set(judged)
    full_coverage = bool(expected and set(left) == set(right) == expected
                         and set(judged) <= expected)
    verified = bool(
        human["meets_threshold"]
        and full_coverage
        and consensus
        and judge_accuracy is not None
        and judge_accuracy >= MIN_AGREEMENT
    )
    return {
        **human,
        "judge_cases": len(shared),
        "consensus_cases": len(consensus),
        "judge_matches": matches,
        "judge_accuracy_on_consensus": judge_accuracy,
        "judge_agreement_threshold": MIN_AGREEMENT,
        "verified": verified,
        "adopted_into_primary_metrics": verified,
        "full_annotation_coverage": full_coverage,
        "note": (
            "双侧覆盖全部已判 case，且双人一致率与 judge-共识一致率均达标后才可采信。"
            if verified
            else "未满足全集覆盖、双 90% 门槛或缺少共识样本；judge 不进主指标。"
        ),
    }


def _judge_run_metadata(path: str | Path) -> dict[str, Any]:
    """读取 judge 运行版本；缺失字段保持 None，不猜测路由."""
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    metadata = payload.get("run_metadata")
    if not isinstance(metadata, dict):
        return {}
    return {
        "judge_prompt_version": metadata.get("judge_prompt_version"),
        "rule_routing_version": metadata.get("rule_routing_version"),
        "model": metadata.get("model"),
    }


def _load_judge_verdicts(path: str | Path) -> dict[str, str]:
    """从 preference_judge 结果 JSON 读取 case_id -> verdict."""
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    cases = payload.get("cases")
    if not isinstance(cases, list):
        raise ValueError("judge results must contain a cases list")
    verdicts: dict[str, str] = {}
    for case in cases:
        if not isinstance(case, dict) or "case_id" not in case or "verdict" not in case:
            raise ValueError("each judge case must contain case_id and verdict")
        if case.get("judge_skipped") or case.get("verdict_source") == "rule":
            # 规则直接给出的标签不是独立 judge 输出，不能拿来验证 judge。
            continue
        verdicts[str(case["case_id"])] = str(case["verdict"]).upper()
    return verdicts


def main() -> int:
    """命令行入口：export / agreement."""
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    export = sub.add_parser("export")
    export.add_argument("--results", required=True)
    export.add_argument("--output", required=True)
    compare = sub.add_parser("agreement")
    compare.add_argument("--left", required=True)
    compare.add_argument("--right", required=True)
    compare.add_argument("--output", default=None)
    evaluate = sub.add_parser("evaluate")
    evaluate.add_argument("--left", required=True)
    evaluate.add_argument("--right", required=True)
    evaluate.add_argument("--judge", required=True, help="preference_judge 结果 JSON")
    evaluate.add_argument("--output", required=True)
    evaluate.add_argument(
        "--allow-same-file-for-smoke-test",
        action="store_true",
        help="仅用于验证空标注/流程；禁止把同一文件当作真实双标",
    )
    args = parser.parse_args()
    setup_logging(level="INFO", fmt="text")

    if args.command == "export":
        count = export_cases(args.results, args.output)
        _logger.info("judge cases exported", count=count, output=str(args.output))
        return 0
    if args.command == "evaluate":
        same_source = str(args.left) == str(args.right)
        if same_source and not args.allow_same_file_for_smoke_test:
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

        left_rows = read_annotation_rows(args.left)
        right_rows = read_annotation_rows(args.right)
        judged = _load_judge_verdicts(args.judge)
        expected_ids = expected_judge_ids(
            json.loads(Path(args.judge).read_text(encoding="utf-8"))["cases"]
        )
        coverage = annotation_coverage(left_rows, right_rows, expected_ids)
        left_labels = load_labels(args.left)
        right_labels = load_labels(args.right)
        result = evaluate_judge(
            left_labels, right_labels, judged, expected_ids=expected_ids
        )
        result["annotation_coverage"] = coverage
        result["left_labeled_cases"] = len(left_labels)
        result["right_labeled_cases"] = len(right_labels)
        result["annotation_status"] = coverage["status"]
        result["coverage_note"] = coverage_warning(coverage)
        result["human_agreement_on_labeled_subset"] = result["raw_agreement"]
        if not coverage["complete"]:
            result["verified"] = False
            result["adopted_into_primary_metrics"] = False
            result["meets_threshold"] = False
            result["raw_agreement"] = None
            result["cohen_kappa"] = None
        result["provenance"] = {
            "left": str(args.left),
            "right": str(args.right),
            "judge": str(args.judge),
            **_judge_run_metadata(args.judge),
            "same_label_source": same_source,
            "human_rubric": HUMAN_RUBRIC_VERSION,
            "smoke_test_only": same_source and args.allow_same_file_for_smoke_test,
            "note": "空 label 表示未标注；同一文件不能算作两位独立标注者。",
        }
        result["official_score"] = None
        output = Path(args.output)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(
            json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        _logger.info(
            "judge evaluation computed",
            verified=result["verified"],
            human_agreement=result["raw_agreement"],
            judge_accuracy=result["judge_accuracy_on_consensus"],
            output=str(output),
        )
        return 0
    result = agreement(load_labels(args.left), load_labels(args.right))
    payload = json.dumps(result, ensure_ascii=False, indent=2)
    if args.output:
        Path(args.output).write_text(payload + "\n", encoding="utf-8")
    _logger.info(
        "judge agreement computed",
        shared_cases=result["shared_cases"],
        raw_agreement=result["raw_agreement"],
        cohen_kappa=result["cohen_kappa"],
        meets_threshold=result["meets_threshold"],
        output=str(args.output) if args.output else None,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
