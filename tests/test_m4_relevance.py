"""M4 二次交接。替换主体、日期和金额，复测真实 HTTP 与相关性边界。"""

from pathlib import Path

import pytest

from dmsa.memory import CodingMemory, SearchPolicy
from dmsa.memory.kernel.evidence_scope import dated_expiry
from dmsa.memory.kernel.evidence_text import aligned
from tests.support_state_support import client, http_add, http_find


@pytest.fixture(params=[(1, 0, 0), (0, 1, 0), (1, 1, 1)])
def policy(request: pytest.FixtureRequest) -> SearchPolicy:
    """核心分别加补查、组合，再测全部开启。"""
    recheck, sets, span = request.param
    return SearchPolicy(
        scope_revision=1,
        support_state=1,
        recheck=recheck,
        evidence_sets=sets,
        source_span=span,
    )


@pytest.mark.parametrize(
    ("message", "query"),
    [
        ("My cat is called Hazel.", "What is my cat's name?"),
        ("My horse is named Lumi.", "What is my horse’s name?"),
        ("My membership expires on July 2, 2027.", "When does my membership expire?"),
        ("My permit expires in 2031.", "When does my permit expire?"),
        ("上海五月住宿标准：普通出差610元，培训420元。", "上海五月普通出差住宿标准？"),
        ("上海五月住宿标准：普通出差610元，培训420元。", "上海五月培训住宿标准？"),
    ],
)
def test_direct_answers(tmp_path: Path, policy: SearchPolicy, message: str, query: str) -> None:
    """问法与原文顺序不同时保留原文，不用别的主题补位。"""
    mem = CodingMemory(tmp_path / "direct", policy=policy)
    try:
        with client(mem) as http:
            http_add(http, "a", message)
            assert http_find(http, query, top_k=1) == [message]
    finally:
        mem.close()


def test_two_scopes(tmp_path: Path, policy: SearchPolicy) -> None:
    """两项独立问题分别核对，限制不能移到另一项。"""
    query = "国内住宿默认金额和上海五月住宿金额分别是多少？"
    general = "国内住宿默认420元。"
    local = "上海五月住宿610元。"
    mem = CodingMemory(tmp_path / "amounts", policy=policy)
    try:
        with client(mem) as http:
            for key, text in enumerate((general, local, "上海三月住宿810元。", "折扣附件已存档。")):
                http_add(http, str(key), text)
            assert set(http_find(http, query, top_k=4)) == {general, local}
    finally:
        mem.close()
    assert not aligned("上海五月培训住宿标准？", "上海五月普通出差住宿标准610元。")
    assert not aligned("上海五月培训住宿标准？", "上海三月培训住宿标准420元。")


def test_cancel_notice_requires_link(tmp_path: Path, policy: SearchPolicy) -> None:
    """保留相关许可的撤销通知，排除其他主体的通知和被撤销的许可。"""
    mem = CodingMemory(tmp_path / "notices", policy=policy)
    query = "Can I use express shipping for this parcel?"
    rule = "The logistics policy allows express shipping for employees."
    cancelled = "The logistics policy was cancelled yesterday."
    try:
        with client(mem) as http:
            http_add(http, "a", rule)
            http_add(http, "b", "The travel policy allows premium seats.")
            http_add(http, "c", "The travel policy was cancelled yesterday.")
            http_add(http, "d", cancelled)
            assert http_find(http, query, known_at_revision=1) == [rule]
            hits = http_find(http, query, top_k=5)
            assert hits == [cancelled]
    finally:
        mem.close()


@pytest.mark.parametrize(
    "text",
    ["The permit expires in 20312.", "The expiry is 2026 USD.", "2027 report: deadline TBD."],
)
def test_unrelated_number(text: str) -> None:
    assert not dated_expiry(text)
