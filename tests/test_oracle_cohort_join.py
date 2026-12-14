"""oracle 标注接进独立队列报告的正常、异常与边界行为。"""

from __future__ import annotations

import copy

import pytest

from benchmarks.coding.oracle_cohort_join import join


def _case(**over: object) -> dict[str, object]:
    """构造一个可满足等长准入的标注用例。"""
    base: dict[str, object] = {
        "repo": "markupsafe",
        "task": "t1",
        "noise": "relevant",
        "kind": "bug",
        "status": "labelled",
        "oracle_ids": ["o1"],
        "control_ids": ["c1"],
        "oracle_confidence": "high",
        "count_length_diff_ratio": 0.0,
        "char_length_diff_ratio": 0.01,
        "char_length_within_5pct": True,
        "n_char_matched_alternatives": 1,
    }
    base.update(over)
    return base


def _row(task: str = "t1") -> dict[str, object]:
    return {
        "repo": "markupsafe",
        "task": task,
        "noise": "relevant",
        "kind": "bug",
        "oracle": "missing_human_label",
        "arms": {"baseline": {}},
    }


def test_join_labels_rows_with_admission() -> None:
    """正常路径：标注折进行，oracle 证据与等长准入随行，输入不被改写。"""
    cohort = {"rows": [_row()], "meta": {"keep": True}}
    labels = {"cases": [_case()]}
    snapshot = copy.deepcopy(cohort)
    report = join(cohort, labels)
    row = report["rows"][0]
    assert row["oracle"]["status"] == "human_labelled"
    assert row["oracle"]["oracle_ids"] == ["o1"]
    assert row["equal_length_control"]["admissible_for_equal_length_control"] is True
    assert report["per_slice"]["bug/relevant"]["human_labelled"] == 1
    assert report["per_slice"]["bug/relevant"]["equal_length_admissible"] == 1
    assert report["official_score"] is None
    assert cohort == snapshot


def test_join_requires_cases_and_rows() -> None:
    """异常路径：输入缺 cases/rows 结构直接报错，不静默产出空报告。"""
    with pytest.raises(ValueError, match="cases"):
        join({"rows": []}, {})
    with pytest.raises(ValueError, match="rows"):
        join({}, {"cases": []})


def test_join_keeps_unlabelled_status_honest() -> None:
    """边界：oracle_only、缺标注与超容差各行都不冒充人工标注或等长对照。"""
    cohort = {"rows": [_row("a"), _row("b"), _row("c")]}
    labels = {
        "cases": [
            _case(
                task="a",
                char_length_within_5pct=False,
                count_length_diff_ratio=0.0,
            ),
            _case(task="c", status="oracle_only"),
        ]
    }
    report = join(cohort, labels)
    blocked, missing, oracle_only = report["rows"]
    assert blocked["oracle"]["status"] == "human_labelled"
    assert blocked["equal_length_control"]["admissible_for_equal_length_control"] is False
    assert blocked["equal_length_control"]["reason"] == (
        "blocked_char_length_out_of_tolerance"
    )
    assert missing["oracle"] == {"status": "missing_human_label", "reason": "no_label_case"}
    assert missing["equal_length_control"] is None
    assert oracle_only["oracle"]["status"] == "oracle_only"
    assert oracle_only["equal_length_control"]["reason"] == "no_control_group_labelled"
    assert report["per_slice"]["bug/relevant"] == {
        "rows": 3,
        "human_labelled": 1,
        "equal_length_admissible": 0,
    }
