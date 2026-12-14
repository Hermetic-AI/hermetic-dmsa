"""门禁 v3 透明度维度(取代信息送达率 / provenance 正确性)的测试."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path

import pytest

from dmsa.gradient.policy import OfflineRSIError, RetrievalPolicy
from dmsa.gradient.replay import run_replay
from dmsa.gradient.replay_gate import gate
from dmsa.gradient.replay_models import (
    GATE_VERSION,
    CaseResult,
    ReplayCase,
    ReplayReport,
    result_dict,
)
from dmsa.memory import CodingMemory, SearchHit, SearchPolicy, SourceMessage
from dmsa.memory.coding.episodes import SUPERSEDED_OUTCOME

CASE = ("y",)
SLICE = "s"


def _report(
    before: tuple[CaseResult, ...], after: tuple[CaseResult, ...]
) -> ReplayReport:
    """构造绑定固定哈希的配对报告."""
    return ReplayReport("b", "c", "corpus", "cases", 5, 1000, 1000, before, after)


def _flat(
    case_id: str,
    chars: int,
    tokens: int,
    supersession: float | None,
    provenance: float | None,
) -> CaseResult:
    """构造召回与排序均满值、仅透明度可变的单例结果."""
    return CaseResult(case_id, CASE, CASE, SLICE, chars, tokens, supersession, provenance)


def test_gate_accepts_transparency_gain_and_pays_for_markers():
    before = _flat("c", 10, 5, 0.0, 1.0)
    after = _flat("c", 30, 20, 1.0, 1.0)
    assert gate(_report((before,), (after,)))


def test_gate_rejects_transparency_regression():
    sup_regression = _report((_flat("c", 10, 5, 1.0, 1.0),), (_flat("c", 10, 5, 0.0, 1.0),))
    assert not gate(sup_regression)
    pro_regression = _report((_flat("c", 10, 5, 1.0, 1.0),), (_flat("c", 10, 5, 1.0, 0.5),))
    assert not gate(pro_regression)


def test_gate_requires_all_or_none_transparency():
    measured = _flat("c1", 10, 5, 0.0, 1.0)
    unmeasured = _flat("c2", 10, 5, None, None)
    gained = _flat("c1", 10, 5, 1.0, 1.0)
    assert not gate(_report((measured, unmeasured), (gained, unmeasured)))
    assert not gate(_report((measured, unmeasured), (gained, _flat("c2", 10, 5, 1.0, 1.0))))


def test_gate_rejects_bad_transparency_values_and_old_versions():
    over = _report((_flat("c", 10, 5, 0.5, 1.0),), (_flat("c", 10, 5, 1.5, 1.0),))
    assert not gate(over)
    boolean = _report((_flat("c", 10, 5, 0.0, 1.0),), (_flat("c", 10, 5, True, 1.0),))
    assert not gate(boolean)
    good = _report((_flat("c", 10, 5, 0.0, 1.0),), (_flat("c", 10, 5, 1.0, 1.0),))
    assert not gate(replace(good, gate_version="offline-rsi-gate-v2"))
    assert not gate(replace(good, gate_version="offline-rsi-gate-v1"))


def test_unmeasured_reports_keep_legacy_rules():
    cost_without_benefit = _report(
        (_flat("c", 10, 5, None, None),), (_flat("c", 30, 20, None, None),)
    )
    assert not gate(cost_without_benefit)
    recall_gain = _report(
        (CaseResult("c", ("x",), ("y",), SLICE, 10, 5),),
        (CaseResult("c", ("y",), ("y",), SLICE, 12, 6),),
    )
    assert gate(recall_gain)


def test_result_dict_and_means_track_transparency():
    unmeasured = _flat("c", 10, 5, None, None)
    assert result_dict(unmeasured).keys() == {
        "case_id",
        "retrieved_ids",
        "relevant_ids",
        "slice",
        "used_chars",
        "used_tokens",
    }
    measured = result_dict(_flat("c", 10, 5, 0.25, 1.0))
    assert measured["supersession_delivery"] == 0.25
    assert measured["provenance_accuracy"] == 1.0
    report = _report((_flat("c", 10, 5, 0.25, 0.5),), (_flat("c", 10, 5, 0.75, 1.0),))
    assert report.mean_supersession_before == 0.25
    assert report.mean_supersession_after == 0.75
    assert report.mean_provenance_before == 0.5
    assert report.mean_provenance_after == 1.0
    legacy = _report((unmeasured,), (unmeasured,))
    assert legacy.mean_supersession_before is None
    assert legacy.mean_supersession_after is None
    assert legacy.mean_provenance_before is None
    assert legacy.mean_provenance_after is None


def _build_memory(root: Path) -> tuple[CodingMemory, tuple[ReplayCase, ...], dict[str, str]]:
    """构造"早期补丁通过→同补丁失败→最终修复通过"的语料, 返回用例与命中真相表."""
    memory = CodingMemory(root / "transparency.sqlite")
    early = (
        SourceMessage("user", "widget_alpha: 早期实现有问题, 需要修复。"),
        SourceMessage(
            "assistant",
            "早期方案: 先用简化实现。\n"
            "```python path=src/widget_alpha.py\n"
            "def handle():\n    return SIMPLE_VALUE\n"
            "```\n验证: pytest tests/test_widget_alpha.py -q: 1 passed",
        ),
    )
    final = (
        SourceMessage(
            "assistant",
            "复核: 早期实现并发下失败。\n"
            "验证: pytest tests/test_widget_alpha.py -q: 1 failed",
        ),
        SourceMessage(
            "assistant",
            "最终方案: 加入版本比较。\n"
            "```python path=src/widget_alpha.py\n"
            "def handle():\n    return check_version()\n"
            "```\n验证: pytest tests/test_widget_alpha.py -q: 1 passed",
        ),
    )
    memory.add("widget-alpha-r1", "u", "s1", early)
    memory.add("widget-alpha-r2", "u", "s1", final)
    rows = [row for row in memory.store.rows("u") if row["role"] == "episode"]
    truth = {
        str(row["id"]): (
            "superseded" if str(row["outcome"]) == SUPERSEDED_OUTCOME else "active"
        )
        for row in rows
    }
    active = tuple(key for key, state in truth.items() if state == "active")
    assert len(rows) == 2
    assert len(active) == 1
    case = ReplayCase("widget_alpha", "u", "早期实现有问题 需要修复", active, "two-round-update")
    return memory, (case,), truth


def _scorer(truth: dict[str, str]):
    """按语料真相计算送达率与 provenance 正确性."""

    def score(case: ReplayCase, hits: Sequence[SearchHit]) -> tuple[float | None, float | None]:
        delivered = 1.0 if any("[supersedes " in hit.content for hit in hits) else 0.0
        graded = []
        for hit in hits:
            state = truth.get(hit.id)
            if state is None:
                continue
            marked = "[superseded by " in hit.content
            graded.append(1.0 if (state == "superseded") == marked else 0.0)
        provenance = sum(graded) / len(graded) if graded else 1.0
        return delivered, provenance

    return score


def test_run_replay_measures_transparency_and_gate_promotes(tmp_path: Path):
    memory, cases, truth = _build_memory(tmp_path)
    try:
        baseline = RetrievalPolicy(SearchPolicy())
        candidate = RetrievalPolicy(SearchPolicy(lineage_window=1))
        report = run_replay(
            memory,
            baseline,
            candidate,
            cases,
            top_k=5,
            max_chars=baseline.search.max_chars,
            max_tokens=baseline.search.max_tokens,
            development_only=True,
            transparency_scorer=_scorer(truth),
        )
        assert report.gate_version == GATE_VERSION
        assert report.mean_supersession_before == 0.0
        assert report.mean_supersession_after == 1.0
        assert report.mean_provenance_before == 1.0
        assert report.mean_provenance_after == 1.0
        assert report.mean_recall_before == report.mean_recall_after
        # 取代标记文本让候选臂变贵, 只有透明度收益豁免能放行。
        assert report.tokens_after > report.tokens_before
        assert gate(report)
    finally:
        memory.close()


def test_run_replay_without_scorer_stays_unmeasured(tmp_path: Path):
    memory, cases, _ = _build_memory(tmp_path)
    try:
        baseline = RetrievalPolicy(SearchPolicy())
        candidate = RetrievalPolicy(SearchPolicy(lineage_window=1))
        report = run_replay(
            memory,
            baseline,
            candidate,
            cases,
            top_k=5,
            max_chars=baseline.search.max_chars,
            max_tokens=baseline.search.max_tokens,
            development_only=True,
        )
        assert report.mean_supersession_before is None
        assert report.before[0].supersession_delivery is None
        # 未测量时按旧规则裁决: 变贵且召回无收益 → 拒绝。
        assert not gate(report)
    finally:
        memory.close()


def test_run_replay_rejects_malformed_transparency_values(tmp_path: Path):
    memory, cases, _truth = _build_memory(tmp_path)
    try:
        baseline = RetrievalPolicy(SearchPolicy())
        candidate = RetrievalPolicy(SearchPolicy(lineage_window=1))
        common = {
            "top_k": 5,
            "max_chars": baseline.search.max_chars,
            "max_tokens": baseline.search.max_tokens,
            "development_only": True,
        }
        with pytest.raises(OfflineRSIError):
            run_replay(
                memory,
                baseline,
                candidate,
                cases,
                transparency_scorer=lambda case, hits: [0.0, 1.0],
                **common,
            )
        with pytest.raises(OfflineRSIError):
            run_replay(
                memory,
                baseline,
                candidate,
                cases,
                transparency_scorer=lambda case, hits: (1.5, 0.0),
                **common,
            )
    finally:
        memory.close()
