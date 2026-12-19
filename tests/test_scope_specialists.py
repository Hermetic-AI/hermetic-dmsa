"""检查跨模型候选的指定条件覆盖口径。"""

from benchmarks.scope_specialists import target_coverage


def test_target_coverage_checks_input_and_counts_unmatched() -> None:
    rows = [
        {
            "text": "华东四月",
            "targets": ["华东", "四月"],
            "output": [{"地点": [{"text": "华东"}, {"text": "华北"}], "时间": [{"text": "四月"}]}],
        },
        {"text": "仅限学生", "targets": ["学生"], "output": {"entities": {"适用对象": ["教师"]}}},
    ]
    result = target_coverage(rows)
    assert result == {"hit": 2, "total": 3, "unmatched_outputs": 2}


def test_empty_candidates() -> None:
    row = {"text": "华东", "targets": ["华东"], "output": {"entities": {"地点": []}}}
    assert target_coverage([row]) == {"hit": 0, "total": 1, "unmatched_outputs": 0}
