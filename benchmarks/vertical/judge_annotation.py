"""人工盲标文件的完整性预检；不读取或导出模型 verdict 作为标签."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from benchmarks.vertical.errors import VerticalEvalError
from benchmarks.vertical.judge_audit import VERDICTS


def read_annotation_rows(path: str | Path) -> list[dict[str, Any]]:
    """读取盲标 JSONL，兼容 UTF-8 BOM，并校验 case_id/label 字段."""
    rows: list[dict[str, Any]] = []
    for number, line in enumerate(
        Path(path).read_text(encoding="utf-8-sig").splitlines(), start=1
    ):
        if not line.strip():
            continue
        item = json.loads(line)
        if not isinstance(item, dict):
            raise VerticalEvalError(f"line {number} must be a JSON object")
        if "case_id" not in item or "label" not in item:
            raise VerticalEvalError(f"line {number} missing case_id or label")
        label = str(item["label"]).strip().upper()
        if label and label not in VERDICTS:
            raise VerticalEvalError(f"line {number} has invalid label: {label!r}")
        rows.append(item)
    return rows


def annotation_coverage(
    left_rows: list[dict[str, Any]],
    right_rows: list[dict[str, Any]],
    expected_ids: set[str] | None = None,
) -> dict[str, Any]:
    """比较两侧全部 ID 与已标 ID；部分标注只给诊断，不视为完整双标."""
    left_all = [str(row["case_id"]) for row in left_rows]
    right_all = [str(row["case_id"]) for row in right_rows]
    if len(left_all) != len(set(left_all)):
        raise VerticalEvalError("left annotation file contains duplicate case_id")
    if len(right_all) != len(set(right_all)):
        raise VerticalEvalError("right annotation file contains duplicate case_id")
    left_ids, right_ids = set(left_all), set(right_all)
    expected = expected_ids if expected_ids is not None else left_ids | right_ids
    left_labels = {
        str(row["case_id"]): str(row["label"]).strip().upper()
        for row in left_rows if str(row["label"]).strip()
    }
    right_labels = {
        str(row["case_id"]): str(row["label"]).strip().upper()
        for row in right_rows if str(row["label"]).strip()
    }
    missing_left = sorted(expected - left_ids)
    missing_right = sorted(expected - right_ids)
    extra_left = sorted(left_ids - expected)
    extra_right = sorted(right_ids - expected)
    unlabeled_left = sorted(expected & left_ids - set(left_labels))
    unlabeled_right = sorted(expected & right_ids - set(right_labels))
    shared_labeled = set(left_labels) & set(right_labels)
    complete = bool(expected) and not (
        missing_left or missing_right or extra_left or extra_right
        or unlabeled_left or unlabeled_right
    )
    return {
        "expected_cases": len(expected),
        "left_rows": len(left_rows),
        "right_rows": len(right_rows),
        "left_labeled_cases": len(left_labels),
        "right_labeled_cases": len(right_labels),
        "shared_labeled_cases": len(shared_labeled),
        "missing_left": missing_left,
        "missing_right": missing_right,
        "extra_left": extra_left,
        "extra_right": extra_right,
        "unlabeled_left": unlabeled_left,
        "unlabeled_right": unlabeled_right,
        "complete": complete,
        "status": "complete" if complete else (
            "pending_human_dual_labels" if not shared_labeled else "partial_human_dual_labels"
        ),
    }


def expected_judge_ids(cases: list[dict[str, Any]]) -> set[str]:
    """从 judge cases 提取唯一 ID；重复或空 ID 是损坏输入."""
    ids = [str(case.get("case_id") or "") for case in cases]
    if not all(ids) or len(ids) != len(set(ids)):
        raise VerticalEvalError("judge cases must have unique non-empty case_id")
    return set(ids)


def coverage_warning(coverage: dict[str, Any]) -> str:
    """生成可审计的未完成原因，避免部分一致率被误读为全集达标."""
    if coverage.get("complete"):
        return "两侧覆盖全部预期 case 且均有合法标签。"
    return (
        "双标未完整覆盖："
        f"expected={coverage.get('expected_cases')}, "
        f"left_labeled={coverage.get('left_labeled_cases')}, "
        f"right_labeled={coverage.get('right_labeled_cases')}, "
        f"shared_labeled={coverage.get('shared_labeled_cases')}; "
        "当前一致率仅为已标共有样本诊断，不能据此 verify 或 calibrate。"
    )
