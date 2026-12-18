"""英文年份紧邻欧元报价时，日期和金额必须命中同一条记录。"""

import re
from pathlib import Path

import pytest

from dmsa.memory import CodingMemory, SourceMessage
from dmsa.memory.coding.models import SearchPolicy
from dmsa.memory.kernel.support_locate import _anchor

QUERY = "Oslo night allowance 2025 EUR 85"
HEADING = "# Northern branch\r\nOnly permanent staff qualify.\r\n"
RATE = "The 2025 Oslo night allowance is EUR 85."
BODY = HEADING + RATE + "\r\nExcept during training."
PREVIOUS = "📋 Notes\r\nThe 2024 Oslo night allowance was EUR 60.\r\n"
PAD = "The office keeps the paper forms. "


@pytest.mark.parametrize(
    ("size", "overlap", "before", "after"), [(420, 48, 10, 35), (1800, 160, 57, 23)]
)
def test_year_and_price(
    tmp_path: Path,
    size: int,
    overlap: int,
    before: int,
    after: int,
) -> None:
    """真实检索同时保留标题、条件、年份、金额、例外和原件坐标。"""
    text = PREVIOUS + PAD * before + "\n" + BODY + "\n# Appendix\n" + PAD * after
    policy = SearchPolicy(
        scope_revision=1,
        support_state=1,
        source_span=1,
        chunk_size=size,
        chunk_overlap=overlap,
        max_chars=4096,
        max_tokens=3200,
    )
    mem = CodingMemory(tmp_path / "db", policy=policy)
    try:
        mem.add("r", "u", "s", [SourceMessage("user", text)])
        hits = mem.search(QUERY, "u", 1)
        assert len(hits) == 1
        head, body = hits[0].content.split("\n", 1)
        span = re.search(r"chars=(\d+):(\d+)", head)
        assert span
        a, b = map(int, span.groups())
        assert body == text[a:b] == BODY
        for wrong in ("2024 EUR 85", "2025 EUR 60", "2025 EUR 850", "2025 USD 85"):
            assert not mem.search(QUERY.replace("2025 EUR 85", wrong), "u", 1)
    finally:
        mem.close()


@pytest.mark.parametrize("price", ["2025 EUR", "EUR 2025", "1250 EUR", "EUR 1250", "EUR 85.50"])
def test_keep_real_amount(price: str) -> None:
    """按金额与币种联合选择，不能将年份、人数或美元价格当作欧元价格。"""
    correct = f"Oslo allowance is {price}."
    other = f"Oslo allowance is {price.replace('EUR', 'USD')}, plus EUR 9."
    query = f"Oslo allowance {price}"
    assert _anchor(other + "\n" + correct, query) == correct
    assert not _anchor(other + "\nNotes.", query)


def test_reject_swapped_fields() -> None:
    """币种和数字都出现时仍要拒绝串错的价格，不能削弱为词袋。"""
    wrong = "The 2025 Oslo night allowance is USD 85 or EUR 60."
    assert not _anchor(wrong + "\nNotes.", QUERY)
    assert _anchor(wrong + "\n" + RATE, QUERY) == RATE
    assert not _anchor(RATE + "\nNotes.", "Oslo night allowance 2025 EUR")


def test_equal_year_and_price() -> None:
    """金额与查询年份碰巧相同时，仍须有独立匹配的年份。"""
    correct = "The 2025 Oslo allowance is EUR 2025."
    other = "The 2024 Oslo allowance is EUR 2025."
    query = "Oslo allowance 2025 EUR 2025"
    assert not _anchor(other + "\nNotes.", query)
    assert _anchor(other + "\n" + correct, query) == correct


def test_preserve_suffix_and_unit() -> None:
    """四位后缀金额后的晚数和百分比不能被改成金额。"""
    price = "Oslo allowance is 2025 EUR 3 nights."
    assert _anchor(price + "\nNotes.", "Oslo allowance 2025 EUR") == price
    assert not _anchor(RATE + "\nNotes.", QUERY + "%")
