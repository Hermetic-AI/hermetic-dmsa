"""分层抽样的正常、异常与边界行为."""

from __future__ import annotations

from typing import Any

import pytest

from benchmarks.vertical.errors import VerticalDatasetError
from benchmarks.vertical.sampling import strata_of, stratified_sample


def _records() -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for kind, count in (("a", 60), ("b", 30), ("c", 10)):
        for index in range(count):
            records.append({"question_id": f"{kind}-{index}", "question_type": kind})
    return records


def test_strata_preserve_first_seen_order() -> None:
    """正常路径：分层键按首次出现顺序，下标属于对应层."""
    strata = strata_of([
        {"question_type": "b"},
        {"question_type": "a"},
        {"question_type": "b"},
    ])
    assert list(strata) == ["b", "a"]
    assert strata["b"] == [0, 2]
    assert strata["a"] == [1]
    assert strata_of([{"question_id": "x"}])["unknown"] == [0]


def test_proportional_sample_is_reproducible_and_sorted() -> None:
    """正常路径：同种子结果一致，数量正确，并按原始顺序返回."""
    records = _records()
    first, meta = stratified_sample(records, 20, seed=7)
    second, _ = stratified_sample(records, 20, seed=7)
    assert [item["question_id"] for item in first] == [
        item["question_id"] for item in second
    ]
    assert len(first) == 20
    assert meta["population"] == 100
    assert meta["selected"] == 20
    assert meta["strata_selected"] == {"a": 12, "b": 6, "c": 2}
    positions = [records.index(item) for item in first]
    assert positions == sorted(positions)


def test_balanced_sample_spreads_small_strata() -> None:
    """正常路径：均衡策略让三层各约 7 题，小层容量不被突破."""
    first, meta = stratified_sample(_records(), 21, strategy="balanced", seed=1)
    assert len(first) == 21
    assert meta["strata_selected"] == {"a": 7, "b": 7, "c": 7}


def test_small_limit_and_small_stratum() -> None:
    """边界：名额少于层数时不强制每层 1 题；容量不足时不超抽."""
    records = _records()
    selected, meta = stratified_sample(records, 2, seed=3)
    assert len(selected) == 2
    assert sum(meta["strata_selected"].values()) == 2
    tiny = [{"question_id": f"a{i}", "question_type": "a"} for i in range(2)]
    tiny += [{"question_id": f"b{i}", "question_type": "b"} for i in range(100)]
    chosen, tiny_meta = stratified_sample(tiny, 10, seed=3)
    assert len(chosen) == 10
    assert tiny_meta["strata_selected"]["a"] <= 2


def test_limit_above_population_returns_all() -> None:
    """边界：名额大于总体时返回全部记录，顺序不变."""
    records = _records()[:5]
    selected, meta = stratified_sample(records, 50)
    assert selected == records
    assert meta["selected"] == 5


def test_invalid_arguments_raise() -> None:
    """异常路径：空记录、非正名额、未知策略必须抛 VerticalDatasetError."""
    with pytest.raises(VerticalDatasetError):
        stratified_sample([], 5)
    with pytest.raises(VerticalDatasetError):
        stratified_sample(_records(), 0)
    with pytest.raises(VerticalDatasetError):
        stratified_sample(_records(), 5, strategy="unknown")
