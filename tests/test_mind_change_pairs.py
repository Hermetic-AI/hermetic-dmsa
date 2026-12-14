"""成对改判题的测试（goal 提示词 P2-A; 研究议程选题四）.

验收三件事: 四类题在事实通道上的配对结果; 「只改一件事」的构造校验会拒绝
改多了的题; 配对评分不会被恒定输出或恒定改口的系统骗过。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from benchmarks.coding.continuous_task import FROZEN, Probe, WriteTurn
from benchmarks.coding.mind_change_cases import (
    CONDITION,
    INVARIANCE,
    LATE,
    REVOKE,
    all_pairs,
    evaluate,
    run_all,
)
from benchmarks.coding.mind_change_pairs import (
    Decision,
    MindChangeError,
    Pair,
    Reading,
    run_sequence,
    single_change,
)
from dmsa.memory import CodingMemory


def factory(tmp_path: Path):  # type: ignore[no-untyped-def]
    """按标签构造独立记忆实例。"""

    def make(label: str) -> CodingMemory:
        return CodingMemory(tmp_path / f"mc-{label}.sqlite")

    return make


def test_all_six_pairs_pass_on_the_fact_channel(tmp_path: Path) -> None:
    """正常路径: 四类六对题两题都符合预期（事实层已实现这些语义）。"""
    report = run_all(factory(tmp_path))
    assert report["n_pairs"] == 6
    assert report["paired_success"] == 6
    assert report["official_score"] is None
    assert {row["kind"] for row in report["results"]} == {INVARIANCE, CONDITION, REVOKE, LATE}


def test_should_change_pairs_actually_change_outputs(tmp_path: Path) -> None:
    """判别性: 条件改变与撤销类的两题读数必须不同, 否则恒定输出也能过。"""
    rows = {row["pair_id"]: row for row in run_all(factory(tmp_path))["results"]}
    assert rows["cond-validity"]["outputs_differ"]
    assert rows["revoke-resupport"]["outputs_differ"]
    assert rows["inv-order"]["outputs_differ"] is False


def test_pair_rejects_more_than_one_change() -> None:
    """异常路径: 一次改了两条证据的题在构造时就被拒绝。"""
    probe = Probe("p", "where does bob live", "Oslo")
    original = (
        Decision("revoke", "bob", "home", "oldest"),
        WriteTurn("w1", ("Bob lives in Oslo.",)),
        probe,
    )
    variant = (WriteTurn("w1", ("Bob lives in Lima.",)), probe)
    with pytest.raises(MindChangeError, match="changes more than one thing"):
        Pair("bad", INVARIANCE, "two_changes", original, variant)


def test_single_change_accepts_reorder_replace_add_and_rejects_probe_edits() -> None:
    """边界条件: 换顺序 / 替换一条 / 增删一条都算只改一件事; 动了题面不算。"""
    events = lambda *lines: tuple(  # noqa: E731 — 测试内短构造
        WriteTurn(f"w{index}", (line,)) for index, line in enumerate(lines)
    )
    assert single_change(events("x", "y"), events("y", "x"))["reordered"]
    assert single_change(events("x"), events("y"))["ok"]
    assert single_change(events("x"), events("x", "y"))["ok"]
    first, moved = Probe("p", "q", "e"), Probe("p", "q", "f")
    assert not single_change((first,), (moved,))["ok"]
    assert not single_change(events("x", "y"), events("z", "w"))["ok"]


def test_run_sequence_only_supports_append_mode(tmp_path: Path) -> None:
    """异常路径: 其他对照组口径不支持（成对改判问的是新证据到来后怎么改）。"""
    with pytest.raises(MindChangeError, match="only support the append mode"):
        run_sequence((), factory(tmp_path), "x", mode=FROZEN)


def test_late_arrival_readings_are_bound_to_marks(tmp_path: Path) -> None:
    """正常路径: 带标记的读按当时版本回放, 晚补录的事实不进入「当时所知」。"""
    pair = next(p for p in all_pairs() if p.kind == LATE)
    result = evaluate(pair, factory(tmp_path))
    then, now = result["variant"]["readings"]["r@then"], result["variant"]["readings"]["r@now"]
    assert "Oslo" in then["text"]
    assert "Lima" not in then["text"]
    assert "Lima" in now["text"]
    assert isinstance(result["variant"]["probes"], dict)
    assert any(isinstance(event, Reading) for event in pair.original)
