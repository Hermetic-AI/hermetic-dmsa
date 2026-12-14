"""跨数据集对比汇总测试."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from benchmarks.vertical.multi_compare import compare, load_report, to_markdown


def _report(kind: str = "locomo") -> dict:
    return {
        "run_metadata": {
            "kind": kind,
            "error_count": 0,
            "sampling": {"mode": "stratified", "strata_selected": {"c1": 2}},
        },
        "metrics": {
            "overall": {
                "sparse_evidence": {
                    "task_count": 2,
                    "answer_accuracy": 0.5,
                    "end_to_end_accuracy": 0.5,
                    "mean_f1": 0.4,
                    "evidence_recall": None,
                    "evidence_recall_tasks": 0,
                    "judge_accuracy_unverified": None,
                    "judge_graded_tasks": 0,
                    "mcq_accuracy": 0.75,
                    "mcq_parsed_rate": 1.0,
                }
            }
        },
    }


def test_compare_flattens_rows(tmp_path: Path) -> None:
    """正常路径：每个 arm 一行，保留抽样与错误元数据."""
    path = tmp_path / "vertical-locomo-qa-100-1207.json"
    summary = compare([(path, _report())])
    assert summary["official_score"] is None
    row = summary["rows"][0]
    assert row["dataset"] == "locomo"
    assert row["arm"] == "sparse_evidence"
    assert row["answer_acc"] == 0.5
    assert row["evidence_recall"] is None
    assert row["strata_selected"] == {"c1": 2}


def test_markdown_has_disclaimer_and_dash_for_none(tmp_path: Path) -> None:
    """边界：None 渲染为 —，并包含不可直接排名的声明."""
    path = tmp_path / "x.json"
    text = to_markdown(compare([(path, _report())]))
    assert "不能" in text
    assert "— (0)" in text
    assert "0.750" in text


def test_load_report_rejects_wrong_shape(tmp_path: Path) -> None:
    """异常路径：缺少 metrics 的 JSON 必须报错."""
    path = tmp_path / "bad.json"
    path.write_text(json.dumps({"rows": []}), encoding="utf-8")
    with pytest.raises(ValueError, match="not a multi_cli report"):
        load_report(path)
