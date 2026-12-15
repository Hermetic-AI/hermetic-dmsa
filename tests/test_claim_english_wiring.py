"""01 的英文断言文法的接线: 按行路由、查询语境与检索时的可见性.

文法本身见 ``tests/test_claim_english.py``。依次验证: 纯英文行走英文词表、含汉字的行走中文
规则且到不了英文解析 (中文输出与接线之前逐字相同)、英文问句解析出同一口径的查询语境、
英文更正在检索时生效而开关关闭时照旧全部交付、国内与境外的范围各管各的。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from dmsa.memory.adapters import claim_sentences
from dmsa.memory.adapters.claim_english import english
from dmsa.memory.kernel.support_revision import query_context
from tests.support_state_support import add, find, memory

WORKDAY = (("day_class", "workday"),)
WEEKEND = (("day_class", "weekend"),)
DOMESTIC = (("region", "domestic"),)


def test_lines_route_by_language() -> None:
    """正常路径: 纯英文行走英文词表, 含汉字的行走中文规则, 同一条消息里可以混着来."""
    text = "工作日喝咖啡。\nOn weekends I drink tea."
    parsed = claim_sentences.parse_claims(text, role="user", default_year=2026)
    assert [(claim.value, claim.guard) for claim in parsed] == [
        ("咖啡", WORKDAY),
        ("tea", WEEKEND),
    ]
    assert parsed[1].span_start == len("工作日喝咖啡。\n")


def test_chinese_lines_never_reach_the_english_parser(monkeypatch: pytest.MonkeyPatch) -> None:
    """关闭与回滚: 含汉字的行走不到英文解析, 中文输出与接线之前逐字相同."""

    def never(*args: object, **kwargs: object) -> None:
        raise AssertionError("english parser must not run for Chinese lines")

    monkeypatch.setattr(claim_sentences, "_english_claims", never)
    parsed = claim_sentences.parse_claims(
        "工作日喝咖啡，周末喝茶。", role="user", default_year=2026
    )
    assert [(claim.value, claim.guard) for claim in parsed] == [
        ("咖啡", WORKDAY),
        ("茶", (("day_class", "weekend"), ("day_class", "workday"))),
    ]
    assert english("On weekdays I drink coffee.") is True
    assert english("工作日喝咖啡。") is False
    assert english("周末 drink coffee。") is False
    assert english("12345") is False


def test_query_context_understands_english_queries() -> None:
    """查询语境: 英文问句解析出与英文断言同一口径的范围词, 中文问句照旧, 边界返回空."""
    assert query_context("What do I like to drink on weekdays?") == WORKDAY
    assert query_context("What is the domestic travel hotel limit?") == DOMESTIC
    assert query_context("工作日喝什么？") == WORKDAY
    assert query_context("What is my dog's name?") == ()
    assert query_context("") == ()


def test_english_claims_change_what_is_delivered_as_current(tmp_path: Path) -> None:
    """端到端: 英文的更正在检索时生效; 开关关闭时照旧全部交付."""
    question = "What do I drink on weekdays?"
    for switch in (1, 0):
        mem = memory(tmp_path / f"on{switch}", scope_revision=switch)
        add(mem, "a0", "On weekdays I drink coffee.")
        add(mem, "a1", "On weekends I drink tea.")
        correction = "I drink milk on weekdays now, no more coffee; weekends unchanged."
        add(mem, "a2", correction)
        shown = find(mem, question)
        assert len(shown) == (1 if switch else 3)
        assert any("milk" in hit for hit in shown)
        mem.close()


def test_scoped_limits_do_not_leak_across_regions(tmp_path: Path) -> None:
    """端到端: 国内与境外的住宿上限各管各的, 金额更正只取代它自己那个范围的旧值."""
    mem = memory(tmp_path / "a", scope_revision=1)
    for index, text in enumerate(
        (
            "Domestic travel hotel limit is 500 yuan.",
            "Overseas travel hotel limit is 900 yuan.",
            "From 2025 the domestic travel hotel limit changed to 600 yuan.",
        )
    ):
        add(mem, f"a{index}", text)
    domestic = find(mem, "What is the domestic travel hotel limit?")
    assert [hit for hit in domestic if "yuan" in hit] == [
        "From 2025 the domestic travel hotel limit changed to 600 yuan."
    ]
    overseas = find(mem, "What is the overseas travel hotel limit?")
    assert [hit for hit in overseas if "yuan" in hit] == [
        "Overseas travel hotel limit is 900 yuan."
    ]
    mem.close()
