"""公开同号反例。逐字检查 HTTP 返回，不能仅验证补查找到过来源。"""

from pathlib import Path

import pytest

from dmsa.memory import CodingMemory, SearchPolicy
from tests.support_state_support import add, client, http_add, http_find
from tests.test_recheck_02_replay import AMOUNT, NEW, OLD, POINTER, RULE, Q
from tests.test_recheck_wiring import chunk_of, stage

LINK = "南湾差旅额度详见修订 R8。"
ASK = "南湾差旅额度是多少？"
OTHER = "修订 R8：货场每月水费上限改为930元。"
SHORT = "修订 R8：上限改为610元。"
RIVAL = "修订 R8：上限改为620元。"


@pytest.mark.parametrize(
    ("pointer", "query", "docs", "expected"),
    [
        (POINTER, Q, ["修订 R7：仓库每月电费上限改为880元。"], POINTER),
        (LINK, ASK, [OTHER], LINK),
        (LINK, ASK, ["修订 R8：南湾货场水费额度为930元。"], LINK),
        (LINK, ASK, [SHORT, RIVAL], LINK),
        (LINK, ASK, [RIVAL, SHORT], LINK),
        (LINK, ASK, [SHORT, OTHER], SHORT),
        (LINK, ASK, [OTHER, SHORT], SHORT),
        (LINK, ASK, [SHORT, SHORT], SHORT),
        (POINTER, Q, [RULE], RULE),
        (OLD, AMOUNT, [NEW], NEW),
    ],
)
def test_linked_amount(
    tmp_path: Path, pointer: str, query: str, docs: list[str], expected: str
) -> None:
    """无干扰、默认宽度。异主题与多解只留指针，保留唯一合法条款。"""
    policy = SearchPolicy(scope_revision=1, support_state=1, recheck=1)
    memory = CodingMemory(tmp_path / "db", policy=policy)
    try:
        with client(memory) as http:
            http_add(http, "a", pointer)
            for index, text in enumerate(docs):
                http_add(http, f"b{index}", text)
            assert http_find(http, query, top_k=1) == [expected]
    finally:
        memory.close()


@pytest.mark.parametrize(
    ("pointer", "query", "rule", "keep"),
    [
        (OLD, AMOUNT, "修订 R7：从2025年起，国内出差住宿上限改为600元。", True),
        ("K23", "修订 K23 是多少？", "修订 K23：设备检修额度改为410元。", True),
        ("K23", "K23", "修订 K23：设备检修额度改为410元。", True),
        ("K23", "设备检修额度是多少？", "修订 K23：设备检修额度改为410元。", True),
        ("K23", "设备检修额度是多少？", "修订 K23：商铺租金改为410元。", False),
        ("设备检修额度详见例外 H3。", "设备检修额度是多少？", "例外 H3：商铺租金为410元。", False),
        ("安全检查周期见修订 B5。", "安全检查周期？", "修订 B5：快递时效为3天。", False),
        (LINK, ASK, "修订 R8：差旅上限改为610元。", True),
    ],
)
def test_link_stage(tmp_path: Path, pointer: str, query: str, rule: str, keep: bool) -> None:
    """强制首轮只见指针，验证原始消耗与候选拒绝，不受排序影响。"""
    memory = CodingMemory(tmp_path / "db", policy=SearchPolicy(recheck=1))
    try:
        add(memory, "a", pointer)
        add(memory, "b", rule)
        source = chunk_of(memory, "b")
        result = stage(memory, query, {chunk_of(memory, "a"): 1.0}, memory.policy)
        assert result.report.outcome.sql_count == 1
        assert result.report.outcome.returned_rows == 1
        assert result.report.merge.added_ids == ((source,) if keep else ())
        assert (source in result.ranks) == keep
        assert (source in result.extra_hits.excluded) != keep
    finally:
        memory.close()
