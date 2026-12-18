"""按适用对象匹配账目，不丢失被要求保留的计价单位。"""

from contextlib import closing
from dataclasses import replace
from pathlib import Path

import pytest

from dmsa.memory import CodingMemory, SearchPolicy
from dmsa.memory.kernel.rate_focus import decide, wants
from tests.support_state_support import client, http_add, http_find

CORE = SearchPolicy(scope_revision=1, support_state=1)
FULL = replace(CORE, recheck=1, evidence_sets=1, source_span=1)
QUERY = "请查实习生的餐费，保留金额、计价单位和领取条件。"
RULE = "餐费（实习生）为18元/人，凭胸卡。"
OTHER = "餐费（实习生导师）为18元/天，凭发票。"
EN = "What is the entry fee for members? Include the amount and rate unit."
RULE_EN = "The entry fee for members is 4.50 EUR per visit, weekdays only."
OTHER_EN = "The entry fee for members abroad is 4.50 EUR per day, by mail."


@pytest.mark.parametrize(
    "policy", [CORE, replace(CORE, recheck=1), replace(CORE, evidence_sets=1), FULL]
)
@pytest.mark.parametrize(
    ("query", "right", "near"), [(QUERY, RULE, OTHER), (EN, RULE_EN, OTHER_EN)]
)
def test_target_rate(
    tmp_path: Path, policy: SearchPolicy, query: str, right: str, near: str
) -> None:
    """同价干扰不能挤掉对象、单位或限定词，其他用户资料不参与消歧。"""
    with closing(CodingMemory(tmp_path / "db", policy=policy)) as mem, client(mem) as http:
        http_add(http, "near", near)
        http_add(http, "rule", right)
        http_add(http, "other", right + "!", user="other")
        assert http_find(http, query, top_k=4) == [right]


@pytest.mark.parametrize(
    "rule",
    [
        OTHER,
        "餐费（实习生）为18元。",
        "餐费（实习生）原为18元/人，现为21元/人。",
        "餐费（实习生）为18元/人，已作废。",
        "报销餐费（实习生）为18元/人。",
    ],
)
def test_never_guess(rule: str) -> None:
    """不同业务、撤销和单位缺失时不视作精确命中。"""
    assert decide(QUERY, {"a": rule}) is None


def test_duplicate_and_unit() -> None:
    """两条都适用时不凭新旧猜测，查询指定单位时按该单位核对。"""
    rows = {"a": RULE, "b": "餐费（实习生）为18元/月，凭合同。"}
    assert decide(QUERY, rows) is None
    assert decide("只查实习生的餐费，每月多少？", rows) == ("b",)
    assert not wants(QUERY, day="2026-02-01")
    assert not wants("比较教师和家长的餐费")
    assert decide(EN, {"x": OTHER_EN}) is None


def test_same_group_word_in_unrelated_clause() -> None:
    """地点、对象只在注记中出现时，不是该对象的费率。"""
    assert decide(EN, {"n": "A visitor pays 15 EUR per visit, no entry fee for members."}) is None
    assert not wants("今晚去哪里？")
    assert not wants("What is the price for students and teachers?")
