"""偏好 embedding 校准的正常、异常与小样本边界测试."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from benchmarks.vertical.preference_calibration import (
    calibrate,
    load_similarities,
)


def _labels(prefix: str, count: int, label: str) -> dict[str, str]:
    """生成连续且前缀唯一的 case 标签."""
    return {f"{prefix}{i}": label for i in range(count)}


def test_calibrate_finds_threshold_on_separable_consensus() -> None:
    """正常路径：正负例可分时阈值分开两类并给出混淆计数."""
    left = {**_labels("a", 10, "ALIGNED"), **_labels("n", 10, "UNRELATED")}
    right = dict(left)
    similarities = {
        key: 0.8 if label == "ALIGNED" else 0.2 for key, label in left.items()
    }
    result = calibrate(left, right, similarities)
    assert result["calibrated"] is True
    assert result["threshold"] == 0.8
    assert result["best"]["true_positive"] == 10
    assert result["best"]["true_negative"] == 10
    assert result["best"]["youden_j"] == 1.0
    assert result["adopted_into_primary_metrics"] is False


def test_cli_rejects_same_file_as_two_annotators(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """异常路径：校准入口同样禁止同文件伪双标."""
    from benchmarks.vertical.preference_calibration import main

    monkeypatch.setattr(
        sys,
        "argv",
        [
            "preference_calibration",
            "--left",
            "same.jsonl",
            "--right",
            "same.jsonl",
            "--judge",
            "judge.json",
            "--output",
            "out.json",
        ],
    )
    with pytest.raises(SystemExit) as exc_info:
        main()
    assert exc_info.value.code == 2


def test_calibrate_rejects_low_human_agreement() -> None:
    """异常路径：双人一致率不足 90% 时即使可分也不采信阈值."""
    left = {**_labels("a", 10, "ALIGNED"), **_labels("n", 10, "UNRELATED")}
    right = dict(left)
    right["a0"] = "VIOLATED"
    right["a1"] = "VIOLATED"
    right["a2"] = "VIOLATED"
    similarities = {key: 0.9 if value == "ALIGNED" else 0.1 for key, value in left.items()}
    result = calibrate(left, right, similarities)
    assert result["meets_threshold"] is False
    assert result["calibrated"] is False
    assert result["threshold"] is None


def test_calibrate_requires_full_similarity_case_coverage() -> None:
    """边界：20 个完整正负例也不能覆盖 judge 中未标/未提供相似度的 case."""
    left = {**_labels("a", 10, "ALIGNED"), **_labels("n", 10, "UNRELATED")}
    similarities = {key: 0.8 if key.startswith("a") else 0.2 for key in left}
    expected = set(left) | {"missing-human-case"}
    result = calibrate(left, dict(left), similarities, expected_ids=expected)
    assert result["full_annotation_coverage"] is False
    assert result["best"] is not None
    assert result["calibrated"] is False
    assert result["threshold"] is None


def test_calibrate_with_too_few_cases_is_uncalibrated() -> None:
    """边界：正负例不足 10 时只给 best，不发布校准阈值."""
    left = {"a": "ALIGNED", "b": "UNRELATED"}
    result = calibrate(left, dict(left), {"a": 0.8, "b": 0.2})
    assert result["positive_cases"] == 1
    assert result["negative_cases"] == 1
    assert result["best"] is not None
    assert result["calibrated"] is False
    assert result["threshold"] is None


def test_calibrate_without_negative_class() -> None:
    """边界：缺少负例不能计算 TPR-FPR，返回 None 而不是抛错."""
    left = _labels("a", 12, "ALIGNED")
    result = calibrate(left, dict(left), dict.fromkeys(left, 0.8))
    assert result["negative_cases"] == 0
    assert result["best"] is None
    assert result["threshold"] is None


def test_load_similarities_validates_cases_and_skips_non_numeric(tmp_path: Path) -> None:
    """异常路径：缺 case_id 报错；布尔/字符串相似度不作为数值."""
    path = tmp_path / "judge.json"
    path.write_text(
        json.dumps(
            {
                "cases": [
                    {"case_id": "a", "embedding_similarity": 0.5},
                    {"case_id": "b", "embedding_similarity": "0.9"},
                    {"case_id": "c", "embedding_similarity": True},
                    {"case_id": "d"},
                ]
            }
        ),
        encoding="utf-8",
    )
    assert load_similarities(path) == {"a": 0.5}
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"cases": [{}]}), encoding="utf-8")
    with pytest.raises(ValueError, match="case_id"):
        load_similarities(bad)
