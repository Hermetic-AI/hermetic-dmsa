"""03 交付回归。全部使用临时库，明确区分自然写入和内部注册。"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from dmsa.memory.coding.budget import estimate_tokens
from dmsa.memory.coding.evidence_pack import build_hits
from dmsa.memory.coding.models import SearchPolicy
from dmsa.memory.kernel.evidence_render import SEPARATOR
from dmsa.memory.kernel.evidence_text import answer_facets, facet_hits
from dmsa.memory.kernel.source_span import bound_digest, span_choices
from dmsa.memory.kernel.span_types import SpanPart, SpanSource
from dmsa.memory.kernel.support_groups import ORIGIN_EXPLICIT
from dmsa.memory.kernel.support_recheck import merge_fact_hits
from dmsa.memory.kernel.support_sets import Proofs, Ranked, pack_sets, query_specs
from tests.support_state_support import (
    APPROVAL,
    CONCLUSION,
    POLICY,
    QUERY,
    TRIP,
    add,
    bodies,
    client,
    http_add,
    http_find,
    memory,
    node_for,
)
from tests.test_recheck_wiring import chunk_of, stage
from tests.test_sets_wiring import APPLIES, RULE, TABLE

CARD = "I can book this trip with a company card."
QUESTION = "What is the Beijing April domestic hotel limit?"
CN = "北京住宿上限是多少？"


@pytest.mark.parametrize(
    ("sentence", "expected"),
    [
        ("上限待定。", set()),
        ("650元", {"amount"}),
        ("Our traffic is unlimited.", set()),
        ("A commonly preferred room.", set()),
        ("650元素", set()),
        ("650元不适用。", {"exception"}),
        ("The fee is USD 65.50.", {"amount"}),
        ("仅限北京。", {"exception"}),
    ],
)
def test_c1(sentence: str, expected: set[str]) -> None:
    assert facet_hits(sentence, query_specs("住宿上限是多少")) == expected


@pytest.mark.parametrize(
    ("query", "text"),
    [
        (CN, "650元"),
        (CN, "北京住宿上限待定。上海住宿上限650元。"),
        ("北京4月住宿上限", "北京14月住宿上限650元。"),
        ("北京住宿上限 v2", "北京住宿上限 v20 为650元"),
        ("北京住宿上限650元", "北京住宿上限1650元"),
        ("北京住宿上限650元", "北京住宿上限650美元"),
        ("北京住宿每晚上限", "北京住宿每月上限650元"),
        ("What is Ann's limit?", "Anna's limit is 600 yuan."),
    ],
)
def test_binding(query: str, text: str) -> None:
    assert "amount" not in answer_facets(text, query_specs(query), query)


def test_natural_http(tmp_path: Path) -> None:
    """纯 HTTP 对照，未登记任何依据。"""
    for active in (0, 1):
        mem = memory(
            tmp_path / str(active), scope_revision=1, support_state=1, evidence_sets=active
        )
        with client(mem) as http:
            for index, text in enumerate((RULE, APPLIES, TABLE)):
                http_add(http, str(index), text)
            assert http_find(http, QUESTION, top_k=2) == [RULE, TABLE]
            assert http_find(http, QUESTION, top_k=1) == [RULE]
            for i, text in enumerate(
                ("北京住宿上限待定。", "上海住宿上限为800元。", "北京住宿上限为650元。")
            ):
                http_add(http, "r" + str(i), text, user="cn")
            result = http_find(http, CN, user="cn", top_k=1)
            if active:
                assert result == ["北京住宿上限为650元。"]
            assert "北京住宿上限待定。" in http_find(http, CN, user="cn")
        mem.close()


@pytest.mark.parametrize("recheck", [0, 1])
def test_c2_http_registered(tmp_path: Path, recheck: int) -> None:
    """内部登记，HTTP 检查最终响应。"""
    mem = memory(
        tmp_path / "db", scope_revision=1, support_state=1, evidence_sets=1, recheck=recheck
    )
    with client(mem) as http:
        for i, text in enumerate((TRIP, POLICY, CONCLUSION, CARD)):
            http_add(http, str(i), text)
        head = node_for(mem, "2", CONCLUSION)
        mem.register_support(
            "u",
            head,
            [node_for(mem, "0", TRIP), node_for(mem, "1", POLICY)],
            origin=ORIGIN_EXPLICIT,
        )
        assert set(http_find(http, QUERY, top_k=3)) == {CONCLUSION, TRIP, POLICY}
        assert CONCLUSION not in http_find(http, QUERY, top_k=2)
        http_add(http, "ok", APPROVAL)
        mem.register_support("u", head, [node_for(mem, "ok", APPROVAL)], origin=ORIGIN_EXPLICIT)
        assert set(http_find(http, QUERY, top_k=2)) == {CONCLUSION, APPROVAL}
    mem.close()


def test_actual_cost_and_visibility(tmp_path: Path) -> None:
    """预算差一时不能借用干扰项，也不能只保留半句。"""
    mem = memory(tmp_path / "db", support_state=1, evidence_sets=1)
    for i, text in enumerate((TRIP, POLICY, CONCLUSION)):
        add(mem, str(i), text)
    mem.register_support(
        "u",
        node_for(mem, "2", CONCLUSION),
        [node_for(mem, "0", TRIP), node_for(mem, "1", POLICY)],
        origin=ORIGIN_EXPLICIT,
    )
    head = chunk_of(mem, "2")
    trip = chunk_of(mem, "0")

    def serve(**limits: int) -> list[str]:
        return [
            hit.content
            for hit in build_hits(
                mem.store,
                "u",
                [head],
                {head: 1.0},
                3,
                replace(mem.policy, **limits),
                query=QUERY,
                notes={trip: "[restricted]\n"},
            )
        ]

    full = serve()
    assert len(full) == 3
    assert "[restricted]" in "".join(full)
    text = SEPARATOR.join(full)
    assert serve(max_chars=len(text), max_tokens=estimate_tokens(text)) == full
    assert not serve(max_chars=len(text) - 1)
    assert not serve(max_tokens=estimate_tokens(text) - 1)
    assert not serve(per_session_limit=2)
    mem.close()


def test_three_origins_same_authorized_span(tmp_path: Path) -> None:
    """真实 02 指针补查、首轮和单独补入的前提都必须经同一闸门。"""
    mem = memory(tmp_path / "db", support_state=1, evidence_sets=1, source_span=1, recheck=1)
    expired = "My gym membership is valid from 2020-01-01 until 2024-12-31."
    rule = "修订 R7：上限改为650元。"
    query = "北岸差旅额度"
    add(mem, "combined", expired + "\n" + rule)
    add(mem, "pointer", "北岸差旅额度详见修订 R7。")
    add(mem, "decision", CONCLUSION)
    cid, pointer, head = (chunk_of(mem, name) for name in ("combined", "pointer", "decision"))
    extra = stage(mem, query, {pointer: 1.0}, mem.policy)
    assert cid in extra.ranks
    mem.register_support(
        "u",
        node_for(mem, "decision", CONCLUSION),
        [node_for(mem, "combined", rule)],
        origin=ORIGIN_EXPLICIT,
    )
    for ranks in ({cid: 1.0}, extra.ranks, {head: 1.0}):
        hits = build_hits(mem.store, "u", list(ranks), dict(ranks), 4, mem.policy, query=query)
        if pointer in ranks:
            hits = merge_fact_hits(hits, extra.extra_hits, 4, mem.policy.max_chars)
        assert rule in bodies(hits)
        actual = next(hit.content for hit in hits if hit.id == cid)
        assert expired not in actual
        assert f"chars={len(expired) + 1}:{len(expired) + 1 + len(rule)}" in actual
    mem.close()


def test_historical_support(tmp_path: Path) -> None:
    mem = memory(tmp_path / "db", support_state=1, evidence_sets=1)
    line = "My gym membership is valid from 2020-01-01 until 2024-12-31."
    add(mem, "p", line)
    add(mem, "h", CONCLUSION)
    mem.register_support(
        "u", node_for(mem, "h", CONCLUSION), [node_for(mem, "p", line)], origin=ORIGIN_EXPLICIT
    )
    head = chunk_of(mem, "h")

    def at(day: str) -> list[str]:
        return bodies(
            build_hits(
                mem.store, "u", [head], {head: 1.0}, 2, mem.policy, query=QUERY, valid_at=day
            )
        )

    assert at("2023-01-01") == [CONCLUSION, line]
    assert not at("2026-01-01")
    mem.close()


def test_span_options_and_delivery_receipt() -> None:
    text = "背景资料。北京住宿上限为650元。仅限四月。其他记录。"
    source = SpanSource("u", "mid", 1, bound_digest("u", "mid", 1, text), 1)
    choices = span_choices(source, (SpanPart(source, 0, text, True),), CN, scope="u", epoch=1)
    assert choices.short
    assert choices.long
    row = {
        "text": text,
        "message_id": "mid",
        "start": 0,
        "end": len(text),
        "session_id": "s",
        "paths": "",
    }
    rows: list[Ranked] = [("p", 0.0, row), ("h", 1.0, {**row, "text": "北京住宿上限为650元。"})]
    proofs: Proofs = {"h": {"": [(("p", ""),)]}}

    def serve(limit: int, unsafe: bool = False) -> list[str]:
        opt = choices.short
        assert opt
        if unsafe:
            loc = opt.location
            end = text.index("仅限")
            opt = replace(opt, location=replace(loc, end=end, excerpt=text[loc.start : end]))
        receipt = pack_sets(
            rows,
            {"h"},
            proofs,
            CN,
            SearchPolicy(max_chars=limit),
            2,
            lambda cid, r, first: "[header]\n",
            {"p": replace(choices, short=opt)},
        )
        assert receipt.planned == receipt.visible
        if receipt.hits:
            assert receipt.revalidate(receipt.hits) == receipt.hits
            assert not receipt.revalidate([h for h in receipt.hits if h.id != "p"])
            assert not receipt.revalidate(
                [replace(h, content="cut") if h.id == "p" else h for h in receipt.hits]
            )
        return [h.content for h in receipt.hits]

    short = serve(1000)
    assert len(short) == 2
    assert "仅限四月" in "".join(short)
    assert "背景资料" not in "".join(short)
    assert text in "".join(serve(1000, True))
    assert not serve(len(SEPARATOR.join(short)), True)


def test_guarded_shortening(tmp_path: Path) -> None:
    mem = memory(tmp_path / "db", scope_revision=1, support_state=1, source_span=1, evidence_sets=1)
    with client(mem) as http:
        text = "I drink milk on weekdays now, no more coffee; weekends unchanged."
        http_add(http, "notice", text)
        assert text in http_find(http, "What do I drink on weekdays?")
    mem.close()


def test_scoped_amount_needs_same_sentence() -> None:
    from dmsa.memory.kernel.evidence_adapter import candidates_from_messages
    from dmsa.memory.kernel.evidence_sets import select_sets

    specs = query_specs("北京四月住宿上限 v2")
    rows = [
        {"id": "a", "text": "北京四月住宿上限 v2 待定。上海四月住宿上限 v2 650元。"},
        {"id": "b", "text": "北京4月住宿上限 v2.1 是800元。"},
    ]
    plan = select_sets(candidates_from_messages(rows, specs), specs=specs)
    assert "amount" not in plan.covered_facets
    rows.append({"id": "c", "text": "北京4月住宿上限 v2 为650元。"})
    fixed = select_sets(candidates_from_messages(rows, specs), specs=specs)
    assert "amount" in fixed.covered_facets
    assert "c" in fixed.order
