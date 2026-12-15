"""03 与真实检索路径的接线测试: Add/Search → 候选 → 证据组合 → 复核.

本文件不改共享检索入口, 只用真实 Add/Search 产出的命中验证适配器与选择器能在
真实返回上工作, 并给 05 提供可直接调用的组装入口。
"""

from __future__ import annotations

import pytest

from dmsa.memory import CodingMemory, SearchPolicy, SourceMessage
from dmsa.memory.kernel.evidence_integration import (
    build_evidence_block,
    candidates_from_hits,
    parse_header,
)
from dmsa.memory.kernel.evidence_models import EvidenceBudget, FacetSpec

SPECS = (
    FacetSpec("scope", keywords=("北京",), label="适用关系"),
    FacetSpec("amount", keywords=("650",), label="金额"),
)

MESSAGES = (
    "国内出差住宿费按一般规定执行，上限 500 元。",
    "国内出差的住宿费上限是 500 元，按一般规定执行。",
    "北京地区出差按乙表执行。",
    "乙表：国内出差住宿费上限 650 元。",
)


@pytest.fixture
def memory(tmp_path):  # type: ignore[no-untyped-def]
    """建一个临时库并写入四条来源消息."""
    store = CodingMemory(tmp_path / "memory.db")
    for index, text in enumerate(MESSAGES):
        store.add(
            f"r{index}",
            "u",
            f"s{index}",
            [SourceMessage("assistant", text)],
        )
    yield store
    store.close()


def test_parse_header_reads_source_fields() -> None:
    """来源头里的字段能原样读回, 正文不受影响."""
    content = (
        "[request=r1 session=s1 message=m1 chars=0:12 role=assistant outcome=reported_success]\n"
        "北京地区出差按乙表执行。"
    )
    fields, body = parse_header(content)
    assert fields["message"] == "m1"
    assert fields["chars"] == "0:12"
    assert body == "北京地区出差按乙表执行。"


def test_parse_header_without_header_keeps_body() -> None:
    """没有来源头时整段当作正文."""
    fields, body = parse_header("没有来源头的正文")
    assert fields == {}
    assert body == "没有来源头的正文"


def test_candidates_from_hits_recover_text_and_span(memory: CodingMemory) -> None:
    """真实命中能还原成候选: 正文、来源与字符区间都在."""
    hits = memory.search("北京 乙表 住宿费", "u", 8, SearchPolicy(exact_weight=0))
    assert hits
    candidates = candidates_from_hits(hits, SPECS)
    assert candidates
    for candidate in candidates:
        assert candidate.text.strip()
        assert candidate.source
        assert candidate.span is not None


def test_real_hits_yield_complementary_evidence_block(memory: CodingMemory) -> None:
    """真实检索结果上, 组合算法选出互补证据并通过复核."""
    hits = memory.search("北京 乙表 住宿费", "u", 8, SearchPolicy(exact_weight=0))
    candidates = candidates_from_hits(hits, SPECS)
    block = build_evidence_block(
        candidates,
        specs=SPECS,
        budget=EvidenceBudget(char_budget=4000, token_budget=2000, max_items=20),
    )
    assert block.report.ok is True
    assert block.plan.covered_facets == frozenset({"scope", "amount"})
    assert "北京" in block.text
    assert "650" in block.text


def test_budget_is_respected_on_real_hits(memory: CodingMemory) -> None:
    """真实命中上收紧预算时, 交付长度仍不超过上限."""
    hits = memory.search("北京 乙表 住宿费", "u", 8, SearchPolicy(exact_weight=0))
    candidates = candidates_from_hits(hits, SPECS)
    budget = EvidenceBudget(char_budget=400, token_budget=400, max_items=5)
    block = build_evidence_block(candidates, specs=SPECS, budget=budget)
    assert len(block.text) <= budget.char_budget
    assert block.plan.total_chars <= budget.char_budget


def test_missing_candidates_are_reported_not_hidden(memory: CodingMemory) -> None:
    """召回不全时, 缺口必须显式出现在方案里."""
    hits = memory.search("完全无关的词", "u", 8, SearchPolicy(exact_weight=0))
    candidates = candidates_from_hits(hits, SPECS)
    block = build_evidence_block(candidates, specs=SPECS)
    assert block.plan.covered_facets != frozenset({"scope", "amount"})
    assert block.plan.missing_facets
