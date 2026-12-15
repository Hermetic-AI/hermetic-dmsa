"""03 子问题规格的领域词典: 答案成分 (数额 / 期限 / 例外) 从查询认出, 按正文说法覆盖.

真值来自句子结构: 一条句子有没有给出数额、期限或限制, 人一眼能看出; 这里不接模型。
依次验证: 成分跟着问法走 (中英文)、说法不会被常见词吃掉、只有成分规格时选得出带数额的
那条、限制句赢得第二个名额、预算只放得下一条时先留一般规则、词典可替换或关闭。
"""

from __future__ import annotations

from typing import Any

from dmsa.memory.kernel.evidence_adapter import candidates_from_messages
from dmsa.memory.kernel.evidence_models import EvidenceBudget
from dmsa.memory.kernel.evidence_sets import select_sets
from dmsa.memory.kernel.evidence_text import facet_hits
from dmsa.memory.kernel.support_spec_lexicon import (
    EXCEPTION,
    Component,
    components,
)

RULE = "The domestic travel hotel limit is 500 yuan."
APPLIES = "In Beijing the special table applies for April trips."
TABLE = "Table B sets the Beijing April limit at 650 yuan."
NOT_APPLY = "This rule does not apply to overseas travel."
OVERSEAS = "The overseas travel hotel limit is 900 yuan."
LIMIT_QUESTION = "What is the domestic travel hotel limit?"


def names(query: str) -> list[str]:
    return [spec.facet for spec in components(query)]


def chosen(query: str, texts: list[str], top_k: int) -> list[str]:
    """只用成分规格跑一遍 03 的选取 (把词典的作用单独隔离出来)."""
    specs = components(query)
    records: list[dict[str, Any]] = [
        {"id": str(index), "text": text, "source": f"m{index}", "score": 1.0 - index / 100}
        for index, text in enumerate(texts)
    ]
    plan = select_sets(
        candidates_from_messages(records, specs),
        specs=specs,
        budget=EvidenceBudget(100_000, 100_000, top_k),
        annotate_missing=False,
    )
    return [texts[int(identifier)] for identifier in plan.order]


def test_components_follow_the_question_in_both_languages() -> None:
    """正常路径: 问数额 → 数额 + 例外; 问期限 → 期限 + 例外; 只问例外 → 例外."""
    assert names("国内差旅住宿上限是多少？") == ["amount", "exception"]
    assert names(LIMIT_QUESTION) == ["amount", "exception"]
    assert names("报销有效期到哪天？") == ["validity", "exception"]
    assert names("When does the passport expire?") == ["validity", "exception"]
    assert names("有哪些例外？") == ["exception"]
    assert names("除特殊规定外还有什么限制？") == ["exception"]


def test_questions_without_a_component_get_no_component_specs() -> None:
    """边界: 不问成分的查询没有成分规格; 英文问法按整词认, 不被更长的单词吃掉."""
    assert names("团队都有谁？") == []
    assert names("What is my dog's name?") == []
    assert names("how to escape the landscape") == []  # cap / fee 都不是整词
    assert names("the fee for extra baggage") == ["amount", "exception"]


def test_marks_are_not_swallowed_by_common_words() -> None:
    """异常路径: coffee 不算 fee, schedule 不算 due, validation 不算 valid, 元素不算元."""
    amount = components("上限多少")
    validity = components("有效期")
    assert facet_hits("I like coffee and the elements of the design.", amount) == frozenset()
    assert facet_hits("The schedule and the validation pass.", validity) == frozenset()
    assert facet_hits("The Hotel Limit is 500 yuan.", amount) == frozenset({"amount"})
    assert facet_hits("住宿上限为500元。", amount) == frozenset({"amount"})
    assert facet_hits("仅限北京出差。", components("例外")) == frozenset({"exception"})
    assert facet_hits(NOT_APPLY, components("例外")) == frozenset({"exception"})


def test_the_line_with_the_answer_component_is_chosen() -> None:
    """正常路径: 查询词一条都对不上时 (中文问英文记), 只有成分规格也选得出带数额的那条."""
    updated = "The domestic travel hotel policy was updated last week."
    assert chosen("国内差旅住宿上限是多少？", [updated, RULE], 1) == [RULE]
    assert chosen("国内差旅住宿上限是多少？", [RULE, updated], 2) == [RULE]


def test_the_limitation_line_wins_the_second_slot() -> None:
    """对照: 问国内上限、只放得下两条时, 「不适用于境外」排在境外的 900 之前."""
    assert chosen(LIMIT_QUESTION, [RULE, NOT_APPLY, OVERSEAS], 2) == [RULE, NOT_APPLY]


def test_a_single_slot_keeps_the_general_rule() -> None:
    """边界: 预算只放得下一条时先留一般规则 (较短); 子问题都覆盖之后其余候选不再加分
    (管线里它们按原相关度顺序接在后面)."""
    question = "What is the Beijing April domestic hotel limit?"
    assert chosen(question, [RULE, APPLIES, TABLE], 5) == [RULE]
    assert chosen(question, [TABLE, APPLIES, RULE], 1) == [RULE]


def test_an_applicability_hint_is_not_the_exception_amount() -> None:
    """对照: 「北京适用特殊表」只提示有例外, 不算例外本身 —— 问数额时要的是例外的数额,
    给提示加分会让它在只放得下两条时挤掉带数额的那条 (开发集回放过这个回退)."""
    specs = components("What is the Beijing April domestic hotel limit?")
    assert facet_hits(APPLIES, specs) == frozenset()
    assert facet_hits(TABLE, specs) == frozenset({"amount"})


def test_the_dictionary_can_be_replaced_or_switched_off() -> None:
    """关闭与回滚: 传入空表即关闭 (没有成分规格); 领域可以换上自己的一张表."""
    assert components(LIMIT_QUESTION, ()) == ()
    team = Component("owner", "负责人", ("谁负责", "owner"), ("负责人", "owner"))
    specs = components("这个模块谁负责？", (team,))
    assert [spec.facet for spec in specs] == ["owner"]
    assert [spec.label for spec in specs] == ["负责人"]
    assert facet_hits("Owner: data platform", specs) == frozenset({"owner"})
    assert components(LIMIT_QUESTION, (team,)) == ()
    assert EXCEPTION.name == "exception"
