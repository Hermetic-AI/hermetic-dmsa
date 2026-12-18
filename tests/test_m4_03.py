"""M4 03 装包与最终回执。只使用本地临时库与合成原件。"""

from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path

import pytest

from dmsa.memory.coding.budget import estimate_tokens
from dmsa.memory.coding.evidence_pack import build_hits
from dmsa.memory.coding.models import SearchHit, SearchPolicy
from dmsa.memory.kernel.evidence_render import SEPARATOR
from dmsa.memory.kernel.source_span import bound_digest, span_choices
from dmsa.memory.kernel.span_types import SpanChoices, SpanPart, SpanSource
from dmsa.memory.kernel.support_gate import GateResult
from dmsa.memory.kernel.support_groups import ORIGIN_EXPLICIT
from dmsa.memory.kernel.support_sets import Delivery, Proofs, Ranked, pack_sets
from tests.support_state_support import (
    CONCLUSION,
    POLICY,
    QUERY,
    TRIP,
    add,
    bodies,
    memory,
    node_for,
)
from tests.test_recheck_wiring import chunk_of
from tests.test_sets_wiring import APPLIES, RULE, TABLE

ASK = "南区住宿上限为多少元？"
MAIN = "南区住宿上限为890元。"
OTHER = "南区住宿上限为780元，仅限员工。"
NOISE = "南区资料存档后移交后勤。"


def row(cid: str, text: str, score: float = 1.0, start: int = 0) -> Ranked:
    return (
        cid,
        score,
        {
            "text": text,
            "message_id": cid,
            "start": start,
            "end": start + len(text),
            "session_id": "s",
            "paths": "",
        },
    )


def header(cid: str, item: Mapping[str, object], first: bool) -> str:
    return f"[{cid} chars={item['start']}:{item['end']}]\n[仅供核验]\n"


def group() -> Delivery:
    """一个三层证明和一个独立的二元证明，前提只能随组交付。"""
    rows = [
        row("h", MAIN, 2),
        row("u", OTHER, 1.9),
        row("d", NOISE, 9),
        row("p", "负责人已经签字。"),
        row("q", "职级符合。"),
        row("v", "申请已核实。"),
    ]
    proofs: Proofs = {
        "h": {"": [(("p", ""),)]},
        "p": {"": [(("q", ""),)]},
        "u": {"": [(("v", ""),)]},
    }
    return pack_sets(rows, {"h", "u", "d"}, proofs, ASK, SearchPolicy(), 6, header)


@pytest.mark.parametrize("bad", ["delete", "rewrite", "note", "head", "qualifier", "id"])
def test_post_filter(bad: str) -> None:
    receipt = group()
    pool = {h.id: h for h in receipt.hits}
    assert set(pool) == {"h", "p", "q", "u", "v"}
    assert len(receipt.planned) == len(receipt.visible) == 3
    assert receipt.revalidate(receipt.hits) == receipt.hits
    target = {"head": "h", "qualifier": "u"}.get(bad, "q")
    prior = pool.pop(target)
    if bad == "note":
        pool[target] = replace(prior, content=prior.content.replace("[仅供核验]\n", ""))
    elif bad == "qualifier":
        pool[target] = replace(prior, content=prior.content.replace("，仅限员工", ""))
    elif bad == "id":
        pool[target] = replace(prior, id="different")
    elif bad != "delete":
        pool[target] = replace(prior, content=prior.content + "。")
    survivors = receipt.revalidate([*pool.values(), SearchHit("alien", prior.content, 9.0)])
    assert {h.id for h in survivors} == ({"h", "p", "q"} if target == "u" else {"u", "v"})


def test_tighter_receipt_budget() -> None:
    receipt = group()
    pair = tuple(h for h in receipt.hits if h.id in {"u", "v"})
    text = SEPARATOR.join(h.content for h in pair)
    n, t = len(text), estimate_tokens(text)
    assert receipt.revalidate(receipt.hits, top_k=2) == pair
    assert receipt.revalidate(receipt.hits, max_chars=n, max_tokens=t) == pair
    assert not receipt.revalidate(pair, max_chars=n - 1)
    assert not receipt.revalidate(pair, max_tokens=t - 1)
    assert not receipt.revalidate(pair, top_k=1)
    assert not receipt.revalidate(pair, top_k=0)


def test_revalidate_alternative_after_deletion() -> None:
    rows = [row("h", MAIN), row("u", OTHER), row("p", "审批已完成。")]
    proofs: Proofs = {"h": {"": [(("u", ""),), (("p", ""),)]}}
    receipt = pack_sets(rows, {"u", "h"}, proofs, ASK, SearchPolicy(), 3, header)
    assert {h.id for h in receipt.hits} == {"h", "u"}
    assert not receipt.revalidate([h for h in receipt.hits if h.id == "h"])
    rows[2] = row("p", "南区住宿上限待定。")
    receipt = pack_sets(rows, {"u", "h", "p"}, proofs, ASK, SearchPolicy(), 3, header)
    assert {h.id for h in receipt.hits} == {"h", "u", "p"}
    for key in ("p", "u"):
        pair = tuple(h for h in receipt.hits if h.id != key)
        assert receipt.revalidate(pair) == pair


@pytest.mark.parametrize("sets", [0, 1])
@pytest.mark.parametrize("limit", ["chars", "tokens"])
def test_only_relevant_affordable_rows(tmp_path: Path, sets: int, limit: str) -> None:
    """非 R7 的独立装包反例。保留真实来源头，故意让高分更正只差一个单位。"""
    mem = memory(tmp_path / "db", evidence_sets=sets, recheck=1)
    full = MAIN + "请保留原始记录。" * 50 + "培训除外。"
    try:
        for key, text in (("main", full), ("noise", NOISE), ("other", OTHER)):
            add(mem, key, text)
        m, d, u = [chunk_of(mem, key) for key in ("main", "noise", "other")]

        def run(ids: list[str], policy: SearchPolicy) -> list[SearchHit]:
            ranks = {key: 3.0 - i for i, key in enumerate(ids)}
            return build_hits(mem.store, "u", ids, ranks, 3, policy, query=ASK)

        only = run([m], mem.policy)
        assert bodies(only) == [full]
        content = only[0].content
        policy = replace(mem.policy, max_chars=len(content), max_tokens=estimate_tokens(content))
        assert run([m, d], policy) == only
        key = "max_" + limit
        tight = replace(policy, **{key: getattr(policy, key) - 1})
        assert not run([m, d], tight)
        assert bodies(run([m, d, u], tight)) == [OTHER]
    finally:
        mem.close()


def test_business_permissions_and_receipt(tmp_path: Path) -> None:
    mem = memory(tmp_path / "db", support_state=1, evidence_sets=1, source_span=1)
    try:
        for key, text in (("h", CONCLUSION), ("t", TRIP), ("p", POLICY)):
            add(mem, key, text)
        mem.register_support(
            "u",
            node_for(mem, "h", CONCLUSION),
            [node_for(mem, "p", POLICY), node_for(mem, "t", TRIP)],
            origin=ORIGIN_EXPLICIT,
        )
        h, p, t = [chunk_of(mem, key) for key in "hpt"]
        seen: list[set[str]] = []
        receipts: list[Delivery] = []

        def resolve(
            rows: Mapping[str, Mapping[str, object]], gate: GateResult | None
        ) -> dict[str, SpanChoices]:
            assert gate is not None
            seen.append(set(rows))
            return {}

        for ids in (set(), {h}, {h, p}, {h, p, t}):
            hits = build_hits(
                mem.store,
                "u",
                [h],
                {h: 1.0},
                3,
                mem.policy,
                query=QUERY,
                allowed_ids=frozenset(ids),
                choices=resolve,
                receipts=receipts,
            )
            assert seen[-1] == ids
            assert receipts[-1].hits == tuple(hits)
            assert {x.id for x in hits} == (ids if t in ids else set())
        assert not receipts[-1].revalidate([x for x in hits if x.id != t])
    finally:
        mem.close()


def test_guard_and_complementary() -> None:
    rows = [row("a", RULE), row("b", APPLIES), row("c", TABLE)]
    question = "What is the Beijing April domestic hotel limit?"
    result = pack_sets(rows, set("abc"), {}, question, SearchPolicy(), 2, header)
    assert {h.id for h in result.hits} == {"a", "c"}
    line = "I drink tea on weekdays now, no more coffee; weekends unchanged."
    q = "What do I drink on weekdays?"
    src = SpanSource("u", "m", 1, bound_digest("u", "m", 1, line), 1)
    choices = span_choices(src, (SpanPart(src, 0, line, True),), q, scope="u", epoch=1)
    receipt = pack_sets([row("m", line)], {"m"}, {}, q, SearchPolicy(), 1, header, {"m": choices})
    assert receipt.hits[0].content.endswith(line)
    changed = replace(receipt.hits[0], content=receipt.hits[0].content.split(";")[0])
    assert not receipt.revalidate([changed])


@pytest.mark.parametrize("damage", ["none", "short", "both", "revision", "anchor", "explicit"])
def test_three_parts(damage: str) -> None:
    left, middle, right = (
        "背景。" * 64 + "北京四月。\n",
        "住宿上限为650元。" + "说明。" * 62 + "\n",
        "培训除外。",
    )
    text = left + middle + right
    q = "北京四月住宿上限650元"
    src = SpanSource("u", "m", 1, bound_digest("u", "m", 1, text), 1)
    parts = tuple(SpanPart(src, a, text[a:b], True) for a, b in [(0, 198), (198, 395), (395, 400)])
    opts = span_choices(src, parts, q, scope="u", epoch=1)
    assert opts.long
    assert opts.short
    r = row("m", middle, start=198)
    if damage in ("short", "both"):
        loc = opts.short.location
        bad = replace(opts.short, location=replace(loc, end=395, excerpt=text[192:395]))
        opts = replace(opts, short=bad, long=None if damage == "both" else opts.long)
    if damage == "revision":
        r = ("m", 1.0, dict(r[2], revision=2))
    if damage == "anchor":
        r = row("m", left)
    if damage == "explicit":
        opts = SpanChoices("unauthorized")

    def run(limit: int) -> Delivery:
        return pack_sets([r], {"m"}, {}, q, SearchPolicy(max_chars=limit), 1, header, {"m": opts})

    receipt = run(1000)
    if damage in ("none", "short"):
        start = 192 if damage == "none" else 0
        assert receipt.hits[0].content == f"[m chars={start}:400]\n[仅供核验]\n" + text[start:]
        assert run(receipt.chars).hits == receipt.hits
        assert not run(receipt.chars - 1).hits
        assert not receipt.revalidate([replace(receipt.hits[0], content=text[192:395])])
    else:
        assert not receipt.hits


@pytest.mark.parametrize(
    "noise", ["南区餐费上限为75元。", "南区印刷费待定。", "南区餐费详见说明。"]
)
def test_same_area_other_expense(noise: str) -> None:
    rows = [row("h", MAIN), row("d", noise, 5)]
    proofs: Proofs = {"h": {"": [(("missing", ""),)]}}
    assert not pack_sets(rows, {"h", "d"}, proofs, ASK, SearchPolicy(), 1, header).hits


def test_recheck_can_keep_two_groups_instead_of_one() -> None:
    rows = [
        row("a", "alpha", 1.5),
        row("b", "beta"),
        row("c", "gamma"),
        row("p", "甲"),
        row("q", "乙"),
        row("r", "丙"),
        row("s", "丁"),
    ]
    proofs: Proofs = {
        "a": {"": [(("p", ""), ("q", ""), ("r", ""))]},
        "b": {"": [(("s", ""),)]},
        "c": {"": [(("s", ""),)]},
    }
    receipt = pack_sets(rows, set("abc"), proofs, "alpha beta gamma", SearchPolicy(), 7, header)
    assert len(receipt.hits) == 7
    assert {h.id for h in receipt.revalidate(receipt.hits, top_k=4)} == {"b", "c", "s"}


@pytest.mark.parametrize("date", ["四月十七日", "十一月三十号", "一月一日", "十二月三十一日"])
def test_chinese_deadline(date: str) -> None:
    text = "北方票据报销截止日期为" + date
    rows = [row("d", "北方票据报销截止日期归档完成。", 5), row("q", text)]
    for query in ("北方票据报销截止日期", "北方票据报销截止日期是什么时候？"):
        receipt = pack_sets(rows, {"d", "q"}, {}, query, SearchPolicy(), 2, header)
        assert [h.id for h in receipt.hits] == ["q"]
        assert receipt.hits[0].content.endswith(text)
