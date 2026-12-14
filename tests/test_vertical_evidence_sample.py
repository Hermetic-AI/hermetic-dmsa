"""分层证据抽样的正常、边界与配对完整性测试."""

from __future__ import annotations

from benchmarks.vertical.evidence_sample import sample_lines, stratified_ids


def _lines() -> list[dict]:
    """构造三种题型、每类三题、每题两臂的证据行."""
    rows = []
    for question_type in ("a", "b", "c"):
        for index in range(3):
            qid = f"{question_type}{index}"
            for arm in ("sparse", "dated"):
                rows.append(
                    {"question_id": qid, "question_type": question_type, "arm": arm}
                )
    return rows


def test_stratified_ids_respects_quota_and_total() -> None:
    """正常路径：每类最多 per_type，总数受控且不重复."""
    ids = stratified_ids(_lines(), per_type=2, total=4, seed=1)
    assert len(ids) == 4
    assert len(set(ids)) == 4
    assert sum(1 for qid in ids if qid.startswith("a")) <= 2
    assert sum(1 for qid in ids if qid.startswith("b")) <= 2
    assert sum(1 for qid in ids if qid.startswith("c")) <= 2


def test_same_seed_is_reproducible() -> None:
    """边界：相同种子得到相同样本，不同种子通常不同."""
    first = stratified_ids(_lines(), per_type=2, seed=7)
    second = stratified_ids(_lines(), per_type=2, seed=7)
    assert first == second
    assert len(first) == 6


def test_sample_lines_keeps_all_arms_and_original_order() -> None:
    """正常路径：同题所有臂一起保留，避免破坏配对比较."""
    lines = _lines()
    ids = ["a0"]
    selected = sample_lines(lines, ids)
    assert [line["arm"] for line in selected] == ["sparse", "dated"]
    assert all(line["question_id"] == "a0" for line in selected)


def test_empty_input_returns_empty() -> None:
    """边界：没有证据时返回空列表而不是报错."""
    assert stratified_ids([], per_type=5) == []
    assert sample_lines([], []) == []
