"""本人决定和显式留空的定向反例，使用合成数据与独立临时库。"""

from contextlib import closing
from pathlib import Path

import pytest

from dmsa.memory import CodingMemory, SearchPolicy
from dmsa.memory.kernel.relevance_intent import subject_query
from dmsa.memory.kernel.support_sets import Ranked, pack_sets, relevant_rows
from tests.support_state_support import client, http_add, http_find

_ZH = "我的摄影机可以出租吗？仅参考我的规定，未写明请留空。"
_CONSENT = "我是否同意借出滑板？只看我自己的决定，未记录就留空。"
_EN = "May I sell my canvases? Only my written rules apply. Return nothing if absent."
_CHOICE = "Did I agree to share my drawings? Only use my notes. Leave blank if unknown."


@pytest.mark.parametrize(
    ("query", "answer", "wrong"),
    [
        (
            "Quote the north pier rule with its exception. You may add the source.",
            "The north pier requires helmets except on Sundays.",
            "The south pier requires helmets except on Sundays.",
        ),
        (
            "摘录泳池的开放规定及例外。若有出处也可附上。",
            "泳池每天开放，周一除外。",
            "球场每天开放，周二除外。",
        ),
        (_ZH, "我的摄影机禁止出租。", "我的摄影机允许出售。"),
        (_ZH, "我的摄影机允许出租。", "你的摄影机允许出租。"),
        (_ZH, "我的摄影机禁止出租。", "我的摄影机包禁止出租。"),
        (_CONSENT, "关于我的滑板，我拒绝外借。", "关于我的滑板，我同意寄出。"),
        (_CONSENT, "我同意借出滑板。", "我的滑板可以外借。"),
        (_CONSENT, "关于我的滑板，我同意借出。", "关于我的滑板。他同意借出。"),
        (_EN, "I permit sales of my canvases.", "I permit sales of my canvas bags."),
        (_EN, "I prohibit sales of my canvases.", "I allow rentals of my canvases."),
        (_EN, "I forbid sales of my canvases.", "I may sell my canvases later."),
        (_CHOICE, "I refuse to share my drawings.", "I can share my drawings."),
        (_CHOICE, "I consent to share my drawings.", "They consent to share my drawings."),
        (_CHOICE, "I agreed to share my drawings.", "I consent to share my drawings folder."),
        (_CHOICE, "I decline to share my drawings.", "I consent to store my drawings."),
        (
            "Quote the north pier rule with its exception. You may add the source. "
            "Exclude the warehouse.",
            "The north pier requires helmets except on Sundays.",
            "The warehouse requires helmets except on Sundays.",
        ),
        (
            "摘录泳池的开放规定及例外。若有出处也可附上，不含分部。",
            "泳池每天开放，周一除外。",
            "分部泳池每天开放，周二除外。",
        ),
    ],
)
def test_subject_action(query: str, answer: str, wrong: str) -> None:
    """干扰排第一，有依据取正确原句，无依据不得拿干扰补位。"""
    for items in ([wrong], [wrong, answer]):
        rows: list[Ranked] = [
            (str(i), 1 - i / 10, {"text": v, "session_id": "s", "paths": ""})
            for i, v in enumerate(items)
        ]
        expected = items[1:]
        assert [r[2]["text"] for r in relevant_rows(rows, query)] == expected
        delivery = pack_sets(
            rows, {r[0] for r in rows}, {}, query, SearchPolicy(), 4, lambda *_: ""
        )
        assert [h.content for h in delivery.hits] == expected


@pytest.mark.parametrize(
    ("query", "answer", "other"),
    [
        (_ZH, "我的摄影机禁止出租。", "我的摄影机允许出租。"),
        (_CHOICE, "I refuse to share my drawings.", "I consent to share my drawings."),
    ],
)
@pytest.mark.parametrize(("check", "sets", "span"), [(1, 0, 0), (0, 1, 0), (1, 1, 1)])
def test_private_policy(
    tmp_path: Path, query: str, answer: str, other: str, check: int, sets: int, span: int
) -> None:
    """他人的同名物品和相反决定不能证明本人意愿。"""
    policy = SearchPolicy(
        scope_revision=1, support_state=1, recheck=check, evidence_sets=sets, source_span=span
    )
    with closing(CodingMemory(tmp_path / "local", policy=policy)) as mem, client(mem) as http:
        http_add(http, "outside", other, user="another")
        assert http_find(http, query, top_k=4) == []
        http_add(http, "inside", answer)
        assert http_find(http, query, top_k=4) == [answer]


@pytest.mark.parametrize(
    "query",
    [
        "Can I sign? Only for approved projects.",
        "谁同意？仅查我的培训合同。",
        "What is permitted? Only my manager can approve.",
    ],
)
def test_keep_limits(query: str) -> None:
    """不得移除另加的范围、主体或合同限定。"""
    assert subject_query(query) == query
