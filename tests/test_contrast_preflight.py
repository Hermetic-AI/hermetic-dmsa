"""对照有效性预检的正常、异常与边界行为测试（方案 §2.2: 未形成有效对照即停）.

覆盖: 五个变化维度的判定、前导窗口只作定位、全组无变化的停机标记、
可触发先验过滤、空样本拒绝、以及真实 CodingMemory 上同策略必无对照的回归。
"""

from __future__ import annotations

import pytest

from benchmarks.coding.contrast_preflight import compare_hits, preflight
from dmsa.errors import DMSAError
from dmsa.gradient.replay_models import ReplayCase
from dmsa.memory import CodingMemory, SearchHit, SearchPolicy, SourceMessage


def hit(cid: str, content: str = "body") -> SearchHit:
    """构造一条命中."""
    return SearchHit(cid, content, 1.0)


def case(cid: str = "c1") -> ReplayCase:
    """构造一个回放样本."""
    return ReplayCase(case_id=cid, user_id="u", query="q", relevant_ids=("x",), slice="s")


class StubMemory:
    """按策略对象返回预设命中的检索桩."""

    def __init__(self, resolver) -> None:
        self._resolver = resolver
        self.calls = 0

    def search(self, query, user_id, top_k, policy, repo=""):
        self.calls += 1
        return self._resolver(policy)


def test_compare_hits_all_dimensions() -> None:
    """正常路径: 五个变化维度各自正确判定."""
    same = compare_hits([hit("a"), hit("b")], [hit("a"), hit("b")])
    assert same["triggered"] is False
    assert same["id_set_changed"] is False
    assert same["order_changed"] is False
    assert same["body_changed"] is False

    candidate_set = compare_hits([hit("a"), hit("b")], [hit("a"), hit("c")])
    assert candidate_set["id_set_changed"] is True
    assert candidate_set["order_changed"] is False

    reorder = compare_hits([hit("a"), hit("b")], [hit("b"), hit("a")])
    assert reorder["id_set_changed"] is False
    assert reorder["order_changed"] is True
    assert reorder["triggered"] is True

    body = compare_hits([hit("a", "old text")], [hit("a", "new text")])
    assert body["body_changed"] is True
    assert body["id_set_changed"] is False


def test_lead_window_is_locator_not_proxy() -> None:
    """边界条件: 差异在前导窗口内时 lead 置位; 只在尾部时仅 body 置位."""
    lead = compare_hits([hit("a", "head " + "x" * 600)], [hit("a", "head " + "y" * 600)])
    assert lead["body_changed"] is True
    assert lead["lead_window_changed"] is True
    tail = compare_hits([hit("a", "x" * 600 + " tail-old")], [hit("a", "x" * 600 + " tail-new")])
    assert tail["body_changed"] is True
    assert tail["lead_window_changed"] is False


def test_preflight_stops_when_nothing_changes() -> None:
    """核心回归（方案 §2.2）: 两臂输入完全相同时必须报无效对照并停机."""
    memory = StubMemory(lambda policy: [hit("a"), hit("b")])
    report = preflight(
        memory, [case("c1"), case("c2")], object(), object(), top_k=5
    )
    assert report["n_triggered"] == 0
    assert report["verdict"] == "no_effective_contrast"
    assert report["stop_expensive_generation"] is True
    assert report["eligibility"] == "unknown_all_eligible"
    assert report["n_eligible"] == 2


class Marked:
    """可打标的策略占位对象（object() 不允许设属性）."""

    baseline = True


def test_preflight_passes_when_inputs_change() -> None:
    """正常路径: 两臂输入有变化时报有效对照, 停机标记关闭."""
    memory = StubMemory(
        lambda policy: (
            [hit("a"), hit("b")] if getattr(policy, "baseline", False) else [hit("a"), hit("z")]
        )
    )
    report = preflight(memory, [case("c1")], Marked(), object(), top_k=5)
    assert report["verdict"] == "effective_contrast"
    assert report["stop_expensive_generation"] is False
    assert report["candidate_changes"] == 1
    assert report["n_triggered"] == 1


def test_preflight_eligibility_filters_and_reports() -> None:
    """边界条件: 提供可触发先验时只统计可触发样本, 并如实标注来源."""
    memory = StubMemory(lambda policy: [hit("a")])
    cases = [case("c1"), case("c2")]
    report = preflight(
        memory, cases, object(), object(), top_k=5, eligible=lambda c: c.case_id == "c1"
    )
    assert report["eligibility"] == "provided"
    assert report["n_eligible"] == 1


def test_preflight_body_only_change_counts_as_triggered() -> None:
    """边界条件: 历史链型变化（ID 不变、正文变）也算已触发."""
    memory = StubMemory(
        lambda policy: (
            [hit("a", "plain")]
            if getattr(policy, "baseline", False)
            else [hit("a", "plain + historical_expectation=tests/test_x.py::test_a")]
        )
    )
    report = preflight(memory, [case("c1")], Marked(), object(), top_k=5)
    assert report["n_triggered"] == 1
    assert report["candidate_changes"] == 0
    assert report["body_changes"] == 1


def test_preflight_rejects_empty_cases() -> None:
    """异常路径: 空样本组直接拒绝, 不产出部分报告."""
    with pytest.raises(DMSAError, match="at least one case"):
        preflight(StubMemory(lambda policy: []), [], object(), object(), top_k=5)


def test_preflight_on_real_memory_same_policy_has_no_contrast(tmp_path) -> None:
    """集成回归: 真实 CodingMemory 上两臂同策略必然无对照、停机标记置位."""
    memory = CodingMemory(tmp_path / "preflight.sqlite")
    try:
        memory.add(
            "r1",
            "u",
            "s1",
            [SourceMessage("user", "Alice lives in Paris from 2020-01-01.")],
        )
        cases = [ReplayCase(case_id="c1", user_id="u", query="where does alice live",
                            relevant_ids=("x",), slice="s")]
        report = preflight(memory, cases, SearchPolicy(), SearchPolicy(), top_k=5)
        assert report["stop_expensive_generation"] is True
        assert report["verdict"] == "no_effective_contrast"
    finally:
        memory.close()
