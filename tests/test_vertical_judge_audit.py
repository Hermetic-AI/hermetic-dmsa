"""judge 双人一致率、标签校验与规则跳过项测试."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from benchmarks.vertical.judge_audit import (
    HUMAN_RUBRIC_VERSION,
    agreement,
    evaluate_judge,
    load_labels,
)


def test_confirmed_rubric_is_distinct_from_proposed_version() -> None:
    """溯源：用户确认后的口径不能继续标记为待确认草案."""
    assert HUMAN_RUBRIC_VERSION == "preference-human-v1-confirmed-2026-12-07"
    assert "pending-confirmation" not in HUMAN_RUBRIC_VERSION


def test_agreement_perfect_and_threshold() -> None:
    """正常路径：完全一致时 raw=1、kappa=1，且达标."""
    left = {"a": "ALIGNED", "b": "VIOLATED"}
    right = {"a": "ALIGNED", "b": "VIOLATED"}
    result = agreement(left, right)
    assert result["raw_agreement"] == 1.0
    assert result["cohen_kappa"] == 1.0
    assert result["meets_threshold"] is True
    assert result["disagreements"] == []


def test_agreement_reports_disagreements_and_kappa() -> None:
    """正常路径：有分歧时列出分歧样本，kappa 低于 1."""
    left = {"a": "ALIGNED", "b": "ALIGNED", "c": "VIOLATED", "d": "UNRELATED"}
    right = {"a": "ALIGNED", "b": "VIOLATED", "c": "VIOLATED", "d": "UNRELATED"}
    result = agreement(left, right)
    assert result["raw_agreement"] == 0.75
    assert result["cohen_kappa"] is not None
    assert result["cohen_kappa"] < 1.0
    assert result["disagreements"][0]["case_id"] == "b"
    assert result["meets_threshold"] is False


def test_agreement_without_shared_cases() -> None:
    """边界：两份标注没有交集时指标为 None，不写 0."""
    result = agreement({"a": "ALIGNED"}, {"b": "ALIGNED"})
    assert result["shared_cases"] == 0
    assert result["raw_agreement"] is None
    assert result["cohen_kappa"] is None
    assert result["meets_threshold"] is False


def test_load_labels_rejects_malformed_line(tmp_path: Path) -> None:
    """异常路径：缺 case_id 或 label 的标注行必须报错."""
    path = tmp_path / "labels.jsonl"
    path.write_text(json.dumps({"case_id": "a"}) + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="missing case_id or label"):
        load_labels(path)
    good = tmp_path / "good.jsonl"
    good.write_text(json.dumps({"case_id": "a", "label": "aligned"}) + "\n", encoding="utf-8")
    assert load_labels(good) == {"a": "ALIGNED"}


def test_evaluate_judge_requires_both_agreement_gates() -> None:
    """正常路径：双人一致与 judge-共识一致均 ≥90% 才采信."""
    left = {f"c{i}": "ALIGNED" for i in range(10)}
    right = dict(left)
    judged = dict(left)
    result = evaluate_judge(left, right, judged)
    assert result["raw_agreement"] == 1.0
    assert result["judge_accuracy_on_consensus"] == 1.0
    assert result["verified"] is True
    assert result["adopted_into_primary_metrics"] is True


def test_evaluate_judge_rejects_low_judge_accuracy() -> None:
    """异常路径：双人完全一致但 judge 只有 80%，仍不得采信."""
    left = {f"c{i}": "ALIGNED" for i in range(10)}
    right = dict(left)
    judged = {key: ("VIOLATED" if key == "c0" or key == "c1" else "ALIGNED") for key in left}
    result = evaluate_judge(left, right, judged)
    assert result["verified"] is False
    assert result["judge_accuracy_on_consensus"] == 0.8
    assert result["meets_threshold"] is True


def test_evaluate_judge_excludes_human_disagreements_from_consensus() -> None:
    """边界：双人分歧样本降低双人一致率，且不进 judge 准确率分母."""
    left = {"a": "ALIGNED", "b": "VIOLATED", "c": "UNRELATED"}
    right = {"a": "ALIGNED", "b": "UNRELATED", "c": "UNRELATED"}
    judged = {"a": "ALIGNED", "b": "VIOLATED", "c": "UNRELATED"}
    result = evaluate_judge(left, right, judged)
    assert result["raw_agreement"] == pytest.approx(2 / 3, abs=0.0001)
    assert result["consensus_cases"] == 2
    assert result["judge_accuracy_on_consensus"] == 1.0
    assert result["verified"] is False


def test_evaluate_judge_requires_full_case_coverage_not_small_perfect_subset() -> None:
    """边界：少量完全一致不能代表全部 30 题已完成双标."""
    left = {f"c{i}": "ALIGNED" for i in range(10)}
    right = dict(left)
    judged = dict(left)
    expected = set(left) | {"missing-from-humans"}
    result = evaluate_judge(left, right, judged, expected_ids=expected)
    assert result["raw_agreement"] == 1.0
    assert result["full_annotation_coverage"] is False
    assert result["verified"] is False


def test_evaluate_judge_allows_rule_skipped_cases_outside_judged_subset() -> None:
    """正常路径：30 题全标但 judge 只处理不确定子集时仍可验证."""
    left = {f"c{i}": "ALIGNED" for i in range(10)}
    right = dict(left)
    judged = {"c0": "VIOLATED"}
    result = evaluate_judge(left, right, judged, expected_ids=set(left))
    assert result["full_annotation_coverage"] is True
    assert result["judge_cases"] == 1
    assert result["judge_accuracy_on_consensus"] == 0.0
    assert result["verified"] is False


def test_evaluate_judge_without_shared_cases_is_unverified() -> None:
    """边界：没有共同样本时不得判为采信."""
    result = evaluate_judge({"a": "ALIGNED"}, {"b": "ALIGNED"}, {"a": "ALIGNED"})
    assert result["shared_cases"] == 0
    assert result["judge_accuracy_on_consensus"] is None
    assert result["verified"] is False


def test_load_labels_accepts_abstained_for_gated_answers(tmp_path: Path) -> None:
    """边界：gated 臂的 UNKNOWN 是合法人工标签，不能被当成非法值."""
    path = tmp_path / "abstained.jsonl"
    path.write_text('{"case_id":"a","label":"ABSTAINED"}\n', encoding="utf-8")
    assert load_labels(path) == {"a": "ABSTAINED"}


def test_load_labels_skips_blank_and_rejects_duplicate_case(tmp_path: Path) -> None:
    """边界：空 label 是未标注；重复 case_id 必须报错而非静默覆盖."""
    blank = tmp_path / "blank.jsonl"
    blank.write_text(
        '{"case_id":"a","label":""}\n{"case_id":"b","label":"ALIGNED"}\n',
        encoding="utf-8",
    )
    assert load_labels(blank) == {"b": "ALIGNED"}
    duplicate = tmp_path / "duplicate.jsonl"
    duplicate.write_text(
        '{"case_id":"a","label":"ALIGNED"}\n{"case_id":"a","label":"VIOLATED"}\n',
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="duplicates case_id"):
        load_labels(duplicate)


def test_load_judge_verdicts_excludes_rule_skipped_cases(tmp_path: Path) -> None:
    """边界：规则跳过项不是独立 judge 输出，不得进入 judge 准确率分母."""
    from benchmarks.vertical.judge_audit import _load_judge_verdicts

    path = tmp_path / "judge.json"
    path.write_text(
        json.dumps(
            {
                "cases": [
                    {"case_id": "rule", "verdict": "ALIGNED", "judge_skipped": True},
                    {"case_id": "model", "verdict": "UNRELATED", "verdict_source": "judge"},
                ]
            }
        ),
        encoding="utf-8",
    )
    assert _load_judge_verdicts(path) == {"model": "UNRELATED"}


def test_evaluate_cli_rejects_same_file_as_independent_annotators(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """异常路径：同一文件不能默认冒充两位标注者."""
    from benchmarks.vertical.judge_audit import main

    monkeypatch.setattr(
        sys,
        "argv",
        [
            "judge_audit",
            "evaluate",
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


def test_load_labels_rejects_unknown_verdict(tmp_path: Path) -> None:
    """异常路径：空标签之外的非法标签必须报错，避免污染一致率."""
    path = tmp_path / "labels.jsonl"
    path.write_text('{"case_id":"a","label":"MAYBE"}\n', encoding="utf-8")
    with pytest.raises(ValueError, match="invalid label"):
        load_labels(path)


