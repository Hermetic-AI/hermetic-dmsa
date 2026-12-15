"""03 完整证据组合: 关系判定、适配层与对照基线测试."""

from __future__ import annotations

import dataclasses

import pytest

from dmsa.memory.kernel.evidence_adapter import candidate_from_message, candidates_from_messages
from dmsa.memory.kernel.evidence_baseline import (
    covered_facets,
    dedup_baseline,
    diversity_baseline,
    ranked_baseline,
)
from dmsa.memory.kernel.evidence_exact import compare_with_reference
from dmsa.memory.kernel.evidence_models import EvidenceBudget, EvidenceSetError
from dmsa.memory.kernel.evidence_relations import (
    compatible,
    conflict_pairs,
    duplicate_representatives,
    intervals_overlap,
    requires_map,
    valid_at,
)
from dmsa.memory.kernel.evidence_sets import select_sets
from tests.evidence_set_samples import MESSAGES, SPECS, sample

BIG = EvidenceBudget(char_budget=4000, token_budget=2000, max_items=20)


def test_same_source_restatement_is_collapsed() -> None:
    """同源近重复只留一条代表."""
    base = sample()[0]
    same_source = dataclasses.replace(base, id="A2", text=base.text + " ")
    candidates = [base, same_source]
    representatives = duplicate_representatives(candidates, 0.93)
    assert representatives == {"A2": "A"}


def test_cross_source_restatement_is_kept() -> None:
    """跨来源复述属于独立依据, 不在这里删除."""
    base = sample()[0]
    other = dataclasses.replace(base, id="A3", source="msg-a3")
    assert duplicate_representatives([base, other], 0.93) == {}


def test_reference_needs_marker_next_to_alias() -> None:
    """只有标记词后直接出现的别名才算明确引用."""
    marked = dataclasses.replace(sample()[3], id="D1", text="北京地区出差按乙表执行。")
    plain = dataclasses.replace(sample()[3], id="D2", text="乙表：北京地区出差执行。")
    target = sample()[4]
    resolved = requires_map([marked, plain, target], {"乙表": "E"})
    assert resolved["D1"] == frozenset({"E"})
    assert resolved["D2"] == frozenset()
    assert resolved["E"] == frozenset()


def test_compatibility_blocks_cross_version_and_cross_period() -> None:
    """版本不同或生效期不相交的候选不能拼成一个结论."""
    old = dataclasses.replace(sample()[4], revision="2023", valid_from=100, valid_to=200)
    new = dataclasses.replace(sample()[4], revision="2024", valid_from=300, valid_to=400)
    assert compatible(old, new) is False
    assert intervals_overlap(old, new) is False
    assert valid_at(old, 150) is True
    assert valid_at(old, 250) is False


def test_conflict_pairs_detect_incompatible_cover() -> None:
    """覆盖同一子问题但版本不相容的两条构成冲突."""
    old = dataclasses.replace(sample()[4], id="E0", revision="2023", text="乙表上限 650 元。")
    new = dataclasses.replace(sample()[4], id="E1", revision="2024", text="乙表上限 650 元。")
    facets = {"E0": frozenset({"amount"}), "E1": frozenset({"amount"})}
    pairs = conflict_pairs([old, new], facets)
    assert ("E0", "E1") in pairs


def test_adapter_derives_guards_and_core_sentences() -> None:
    """适配层从正文派生必要原句与否定限制."""
    record = {
        "id": "G",
        "text": "乙表：国内出差住宿费上限 650 元；一线城市不适用乙表。",
        "source": "msg-g",
        "score": 0.5,
        "aliases": ["乙表"],
    }
    candidate = candidate_from_message(record, SPECS)
    assert "一线城市不适用乙表。" in candidate.guards
    assert candidate.required_spans
    assert candidate.facets == frozenset({"amount"})


def test_adapter_rejects_incomplete_record() -> None:
    """异常路径: 缺标识或正文的记录直接拒绝."""
    with pytest.raises(EvidenceSetError):
        candidate_from_message({"id": "", "text": "正文"}, SPECS)
    with pytest.raises(EvidenceSetError):
        candidate_from_message({"id": "X", "text": "  "}, SPECS)


def test_adapter_accepts_batch_of_messages() -> None:
    """批量适配保持输入顺序."""
    candidates = candidates_from_messages(MESSAGES, SPECS)
    assert [candidate.id for candidate in candidates] == ["A", "B", "C", "D", "E"]


def test_ranking_baselines_cannot_cover_the_pair() -> None:
    """对照: 同一预算下逐条基线只拿到复述, 证据组合才凑齐完整依据."""
    candidates = sample()
    facets = {candidate.id: candidate.facets for candidate in candidates}
    required = frozenset({"scope", "amount"})
    budget = EvidenceBudget(char_budget=100, token_budget=1000, max_items=20)
    plan = select_sets(candidates, specs=SPECS, budget=budget)
    for baseline in (
        ranked_baseline(candidates, budget),
        dedup_baseline(candidates, budget),
        diversity_baseline(candidates, budget),
    ):
        assert baseline.selected == ("A", "B")
        assert covered_facets(baseline.selected, facets, required) == frozenset()
    assert plan.order == ("D", "E")
    assert plan.covered_facets == required


def test_adapter_carries_source_metadata() -> None:
    """适配层搬运来源、日期、字符区间与可见性字段."""
    record = {
        "id": "H",
        "text": "北京地区出差按乙表执行。",
        "source": "msg-h",
        "score": "0.4",
        "date": "2024-05-01",
        "span": (10, 42),
        "valid_from": 100,
        "valid_to": 200,
        "visible": False,
        "active": False,
    }
    candidate = candidate_from_message(record, SPECS)
    assert candidate.source == "msg-h"
    assert candidate.score == 0.0
    assert candidate.date == "2024-05-01"
    assert candidate.span == (10, 42)
    assert candidate.valid_from == 100
    assert candidate.visible is False
    assert candidate.active is False


def test_compare_with_reference_reports_both_arms() -> None:
    """离线参照与在线算法的覆盖可以并排核对."""
    online, offline = compare_with_reference(sample(), specs=SPECS, budget=BIG)
    assert online == offline == frozenset({"scope", "amount"})


def test_baseline_and_plan_use_the_same_budget_accounting() -> None:
    """对照: 基线与组合算法共用同一套渲染与计费口径."""
    candidates = sample()
    baseline = ranked_baseline(candidates, BIG)
    assert baseline.chars == len(baseline.text)
    assert baseline.tokens > 0
    assert baseline.selected[0] == "A"
