"""gold 未入选行归因的测试：互斥原因、异常前提与空分母边界。"""

from __future__ import annotations

import pytest

from benchmarks.vertical.miss_attribution import REASONS, attribute, miss_reason


def _row(*, selected: bool, delivered: bool, correct: bool, abstained: bool = False) -> dict:
    return {
        "selected": {"gold_in_top_k": selected},
        "delivered": {"answer_in_delivered": delivered},
        "substring": correct,
        "abstained": abstained,
    }


def test_reasons_partition_answered_misses() -> None:
    rows = [
        _row(selected=False, delivered=True, correct=False),
        _row(selected=False, delivered=True, correct=True),
        _row(selected=False, delivered=False, correct=False),
        _row(selected=False, delivered=False, correct=False, abstained=True),
        _row(selected=True, delivered=True, correct=True),
    ]
    report = attribute(rows)
    assert report["n_miss"] == 4
    assert report["n_miss_answered"] == 3
    assert report["n_miss_abstained"] == 1
    assert report["reasons"] == {
        "answer_in_delivered_but_wrong": 1,
        "answer_in_delivered_and_correct": 1,
        "answered_without_answer_in_delivered": 1,
    }
    assert report["substantive_answer_on_miss"] == pytest.approx(0.75)
    assert report["wrong_answer_rate_on_miss"] == pytest.approx(2 / 3)
    assert sum(report["reason_rates"].values()) == pytest.approx(1.0)


def test_miss_reason_rejects_selected_and_abstained() -> None:
    with pytest.raises(ValueError, match="not a miss"):
        miss_reason(_row(selected=True, delivered=True, correct=True))
    with pytest.raises(ValueError, match="abstained"):
        miss_reason(_row(selected=False, delivered=True, correct=True, abstained=True))


def test_attribute_handles_empty_and_all_answered() -> None:
    empty = attribute([])
    assert empty["n_miss"] == 0
    assert empty["substantive_answer_on_miss"] is None
    assert empty["wrong_answer_rate_on_miss"] is None
    assert set(empty["reasons"]) == set(REASONS)

    all_answered = attribute([_row(selected=False, delivered=False, correct=True)])
    assert all_answered["substantive_answer_on_miss"] == 1.0
    assert all_answered["wrong_answer_rate_on_miss"] == 0.0
