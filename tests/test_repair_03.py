"""03 共享过滤回归。所有实体和数值均为本地合成，正负行独立核对。"""

from __future__ import annotations

from contextlib import closing
from pathlib import Path

import pytest

from dmsa.memory import CodingMemory, SearchPolicy
from dmsa.memory.kernel.evidence_text import answer_facets
from dmsa.memory.kernel.support_sets import Ranked, pack_sets, query_specs, relevant_rows
from tests.support_state_support import client, http_add, http_find


def ranked(*texts: str) -> list[Ranked]:
    """让干扰行优先入池，避免错误地依赖召回顺序。"""
    return [
        (str(i), 1 - i / 20, {"session_id": "s", "paths": "", "text": t})
        for i, t in enumerate(texts)
    ]


@pytest.mark.parametrize(
    ("question", "answer", "wrong"),
    [
        (
            "只摘录高温津贴的适用限制和上限。",
            "仅限室外，高温津贴上限为93元。",
            "低温津贴上限39元。",
        ),
        ("只取离场时的核对部门，无记录留空。", "离场时财务部核对。", "入场时财务部核对。"),
        ("只取离场时的核对部门，无记录留空。", "离场时财务部核对。", "离场时财务部登记。"),
        ("我一般排练时在哪吃饭？只给所问场景。", "排练时我在后台吃饭。", "演出时我在外面吃饭。"),
        (
            "Only give the application deadline. Leave empty if absent.",
            "Application closes on Founders Day.",
            "Application opens on Founders Day.",
        ),
        (
            "Only give the application deadline. Leave empty if absent.",
            "Application ends on Tuesday.",
            "Registration ends on Tuesday.",
        ),
        (
            "Only give the application deadline. Leave empty if absent.",
            "Application is due by Sunday.",
            "Application closes on 45 dollars.",
        ),
        (
            "Only give the morning class time. Leave empty if absent.",
            "Morning class is at 8am.",
            "Morning class is at the gym.",
        ),
        (
            "Only give the outer wall colour. Leave empty if absent.",
            "The outer wall is ochre.",
            "The inner wall is grey.",
        ),
        (
            "Only give the outer wall shade. Leave empty if absent.",
            "The outer wall appears green.",
            "The outer wall is missing.",
        ),
        (
            "Only give the outer wall shade. Leave empty if absent.",
            "The outer wall appears green.",
            "The outer wall is 14 meters tall.",
        ),
        (
            "Only give the outer wall colour. Leave empty if absent.",
            "The outer wall is red.",
            "The outer wall colour is unknown.",
        ),
        ("只取离场时的核对部门，无记录留空。", "离场时财务部核对。", "离场时。财务部核对。"),
        (
            "Only give the application deadline. Leave empty if absent.",
            "Application ends on Friday.",
            "Application is open. Registration ends on Friday.",
        ),
        ("仅查西区住宿金额。", "西区住宿金额790元。", "西区资料附件印刷费70元。"),
        (
            "Only quote the coastal shipping cap and condition.",
            "Coastal shipping allows 17 crates with insurance only.",
            "Inland shipping allows 78 crates with insurance only.",
        ),
        (
            "Only give the urgent delivery fee.",
            "Urgent delivery costs 33 pounds.",
            "Standard delivery costs 33 pounds.",
        ),
        (
            "What do I carry during skating? Only that activity.",
            "During skating I carry a towel.",
            "I carry a flask during hiking.",
        ),
        (
            "Only show the bakery address. Leave empty if unspecified.",
            "The bakery address is Pine Lane.",
            "The bakery owner is Flo.",
        ),
        ("只取社团借用地点，没写请留空。", "社团借用地点是东门。", "社团归还地点是西门。"),
        (
            "Where do I sit on a ferry? Only that setting.",
            "On a ferry I sit outside.",
            "On a train I sit near the door.",
        ),
    ],
)
def test_shared(question: str, answer: str, wrong: str) -> None:
    """核对 02 和 03 同一候选池，缺少正例时都不能使用干扰行。"""
    for rows, expected in ((ranked(wrong, answer), [answer]), (ranked(wrong), [])):
        assert [r[2]["text"] for r in relevant_rows(rows, question)] == expected
        result = pack_sets(
            rows, {r[0] for r in rows}, {}, question, SearchPolicy(), 3, lambda *_: ""
        )
        assert [h.content for h in result.hits] == expected


@pytest.mark.parametrize(
    ("query", "body"),
    [
        (
            "Only quote the transit grant cap and condition.",
            "Transit grant allows 8 crates with a permit.",
        ),
        (
            "Quote the condition for waiving the park fee.",
            "The park fee is waived only for volunteers.",
        ),
        ("申请截止日和申请地点？", "申请地点为三楼大厅。"),
    ],
)
def test_not_currency(query: str, body: str) -> None:
    """能支持条件或并列属性，不凭件数或词面捏造货币答案。"""
    assert relevant_rows(ranked(body), query)
    assert "amount" not in answer_facets(body, query_specs(query), query)


def test_real_only_and_priority() -> None:
    """语义限制词不删除，只有显式主次才优先选取主问题。"""
    assert "exception" in {s.facet for s in query_specs("Is access only for visitors?")}
    assert "exception" in {s.facet for s in query_specs("Quote only if eligible.")}
    rows = ranked("The album price is low.", "The album is titled River.")
    result = pack_sets(
        rows,
        {"0", "1"},
        {},
        "Find the album title first. Price is optional.",
        SearchPolicy(),
        1,
        lambda *_: "",
    )
    assert [h.id for h in result.hits] == ["1"]


@pytest.mark.parametrize(("sets", "recheck"), [(1, 0), (0, 1), (1, 1)])
def test_http_scope(tmp_path: Path, sets: int, recheck: int) -> None:
    """经真实本地 Add/Search 入口核对同动作不同场景。"""
    policy = SearchPolicy(scope_revision=1, support_state=1, evidence_sets=sets, recheck=recheck)
    answer = "During sailing I wear a fleece."
    with closing(CodingMemory(tmp_path / "local.db", policy=policy)) as mem, client(mem) as http:
        http_add(http, "x", "During cooking I wear an apron.")
        http_add(http, "y", answer)
        assert http_find(http, "What do I wear during sailing? Only that setting.", top_k=3) == [
            answer
        ]


def test_applicable_deadline() -> None:
    """通则可用，匹配人群的专门规定优先。"""
    query = "Only give the applicable filing deadline for visiting students."
    default = "The default filing deadline for students is Monday."
    specific = "Visiting students have a filing deadline of Friday."
    assert relevant_rows(ranked(default), query)
    result = pack_sets(
        ranked(default, specific), {"0", "1"}, {}, query, SearchPolicy(), 1, lambda *_: ""
    )
    assert [h.content for h in result.hits] == [specific]


def test_measure_priority() -> None:
    """同主题时长度单位支持长度问题，时间单位不能填位。"""
    question = "Get the bridge length first. Duration is optional."
    answer = "The bridge spans 235 meters."
    result = pack_sets(
        ranked("The bridge takes 4 minutes.", answer),
        {"0", "1"},
        {},
        question,
        SearchPolicy(),
        1,
        lambda *_: "",
    )
    assert [h.content for h in result.hits] == [answer]
