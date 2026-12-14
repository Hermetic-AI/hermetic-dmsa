"""人工盲标完整性、部分标注和 BOM 的正常/异常/边界测试."""

from __future__ import annotations

from pathlib import Path

import pytest

from benchmarks.vertical.errors import VerticalEvalError
from benchmarks.vertical.judge_annotation import (
    annotation_coverage,
    coverage_warning,
    expected_judge_ids,
    read_annotation_rows,
)


def _rows(ids: list[str], labels: dict[str, str] | None = None) -> list[dict]:
    """构造指定 ID 与标签的标注行；默认全部空白."""
    labels = labels or {}
    return [{"case_id": key, "label": labels.get(key, "")} for key in ids]


def test_complete_coverage_requires_all_ids_and_labels() -> None:
    """正常路径：两侧 ID 全集一致且全部有标签才 complete."""
    ids = ["q1", "q2", "q3"]
    left = _rows(ids, {"q1": "ALIGNED", "q2": "VIOLATED", "q3": "UNRELATED"})
    right = _rows(ids, {"q1": "ALIGNED", "q2": "UNRELATED", "q3": "ABSTAINED"})
    coverage = annotation_coverage(left, right, {"q1", "q2", "q3"})
    assert coverage["complete"] is True
    assert coverage["status"] == "complete"
    assert coverage["shared_labeled_cases"] == 3
    assert "不能" not in coverage_warning(coverage)


def test_partial_labels_are_diagnostic_not_complete() -> None:
    """边界：少量 100% 一致也不能覆盖其余未标/缺失 ID."""
    expected = {"q1", "q2", "q3"}
    left = _rows(["q1", "q2"], {"q1": "ALIGNED", "q2": "ALIGNED"})
    right = _rows(["q1", "q2"], {"q1": "ALIGNED"})
    coverage = annotation_coverage(left, right, expected)
    assert coverage["complete"] is False
    assert coverage["status"] == "partial_human_dual_labels"
    assert coverage["shared_labeled_cases"] == 1
    assert coverage["unlabeled_right"] == ["q2"]
    assert coverage["missing_left"] == ["q3"]
    assert "不能据此 verify" in coverage_warning(coverage)


def test_extra_ids_and_duplicates_fail() -> None:
    """异常路径：额外 ID 与重复 ID 不能被静默忽略."""
    expected = {"q1"}
    extra = annotation_coverage(_rows(["q1", "extra"]), _rows(["q1"]), expected)
    assert extra["complete"] is False
    assert extra["extra_left"] == ["extra"]
    with pytest.raises(VerticalEvalError, match="duplicate"):
        annotation_coverage(_rows(["q1", "q1"]), _rows(["q1"]), expected)


def test_empty_expected_set_cannot_be_complete() -> None:
    """边界：空文件/空 expected 不能被当成全集 100%."""
    coverage = annotation_coverage([], [], set())
    assert coverage["complete"] is False
    assert coverage["status"] == "pending_human_dual_labels"
    assert coverage["expected_cases"] == 0


def test_read_rows_supports_bom_and_rejects_bad_labels(tmp_path: Path) -> None:
    """异常路径：Windows BOM 可读，非法标签和非对象行拒绝."""
    path = tmp_path / "labels.jsonl"
    path.write_bytes(b'\xef\xbb\xbf{"case_id":"q1","label":"aligned"}\n')
    rows = read_annotation_rows(path)
    assert rows[0]["label"] == "aligned"
    path.write_text('{"case_id":"q1","label":"MAYBE"}\n', encoding="utf-8")
    with pytest.raises(VerticalEvalError, match="invalid label"):
        read_annotation_rows(path)
    path.write_text("[]\n", encoding="utf-8")
    with pytest.raises(VerticalEvalError, match="JSON object"):
        read_annotation_rows(path)


def test_expected_judge_ids_rejects_duplicates_and_empty() -> None:
    """异常路径：judge ID 损坏时不能确定完整覆盖集合."""
    assert expected_judge_ids([{"case_id": "q1"}]) == {"q1"}
    with pytest.raises(VerticalEvalError, match="unique"):
        expected_judge_ids([{"case_id": "q1"}, {"case_id": "q1"}])
    with pytest.raises(VerticalEvalError, match="unique"):
        expected_judge_ids([{"case_id": ""}])
