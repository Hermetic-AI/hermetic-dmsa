"""04 → 03/05 只读交接。跨片部分由模拟授权适配器提供，非双接口验收。"""

from dataclasses import replace
from pathlib import Path

import pytest

from dmsa.memory import CodingMemory, SourceMessage
from dmsa.memory.coding.budget import estimate_tokens
from dmsa.memory.coding.ids import message_id
from dmsa.memory.coding.models import SearchPolicy
from dmsa.memory.kernel.source_span import bound_digest, span_choices
from dmsa.memory.kernel.span_types import SourceSpanError, SpanLocation, SpanPart, SpanSource
from dmsa.memory.kernel.support_locate import locate_rewrites

PRE = "北京四月。"
RATE = "住宿上限为650元。"
POST = "培训除外。"
BODY = PRE + RATE + POST
QUERY = "北京四月住宿上限"
TEXT = "背景。" * 70 + BODY + "背景。" * 70
SOURCE = SpanSource("u", "m", 1, bound_digest("u", "m", 1, TEXT), 3)
LEFT = TEXT.index(RATE)
RIGHT = TEXT.index(POST)
PARTS = (
    SpanPart(SOURCE, 0, TEXT[:LEFT], True),
    SpanPart(SOURCE, LEFT, RATE, True),
    SpanPart(SOURCE, RIGHT, TEXT[RIGHT:], True),
)


def header(location: SpanLocation) -> str:
    return f"[message={location.source_id} chars={location.start}:{location.end}]\n[例外]\n"


@pytest.mark.parametrize("overlap", [0, 1, 6])
def test_atomic_context(overlap: int) -> None:
    top, mid, last = PARTS
    top = replace(top, text=TEXT[: LEFT + overlap])
    last = replace(last, start=RIGHT - overlap, text=TEXT[RIGHT - overlap :])
    result = span_choices(
        SOURCE,
        (last, mid, top),
        QUERY,
        scope="u",
        epoch=3,
        known_rev=1,
        prefix=header,
        max_chars=len(BODY),
    )
    assert result.reason == "ok"
    assert result.short
    assert result.long
    for choice in (result.short, result.long):
        loc = choice.location
        assert loc.complete
        assert TEXT[loc.start : loc.end] == loc.excerpt
        assert loc.target == (LEFT, RIGHT)
        assert [TEXT[a:b] for a, b in loc.required] == [PRE, RATE, POST]
        assert all(loc.start <= a < b <= loc.end for a, b in loc.required)
        assert choice.rendered == header(loc) + loc.excerpt
        assert choice.chars == len(choice.rendered)
        assert choice.tokens == estimate_tokens(choice.rendered)
    assert result.short.location.excerpt == BODY
    assert result.long.location.excerpt == TEXT


@pytest.mark.parametrize(
    ("issue", "reason"),
    [
        ("foreign", "unauthorized"),
        ("denied", "unauthorized"),
        ("revoked", "revoked"),
        ("revision", "source_mismatch"),
        ("source", "source_mismatch"),
        ("hole", "context_missing"),
        ("overlap", "overlap_mismatch"),
        ("edited", "digest_mismatch"),
        ("missing", "digest_missing"),
        ("old", "stale_snapshot"),
        ("cleared", "stale_snapshot"),
        ("truncated", "digest_mismatch"),
        ("empty", "source_missing"),
        ("other", "unauthorized"),
        ("relabel", "digest_mismatch"),
    ],
)
def test_refuse_untrusted_context(issue: str, reason: str) -> None:
    top, mid, last = PARTS
    source = SOURCE
    if issue == "foreign":
        top = replace(top, source=replace(source, scope="v"))
    if issue == "denied":
        last = replace(last, visible=False, text="无权查看的相邻材料。")
    if issue == "revoked":
        last = replace(last, revoked=True)
    if issue == "revision":
        mid = replace(mid, source=replace(source, revision=2))
    if issue == "source":
        last = replace(last, source=replace(source, source_id="other"))
    if issue == "hole":
        mid = replace(mid, start=LEFT + 1)
    if issue == "overlap":
        last = replace(last, start=RIGHT - 1)
    if issue == "edited":
        mid = replace(mid, text=RATE.replace("650", "999"))
    if issue == "missing":
        source = replace(source, digest="")
    if issue == "truncated":
        last = replace(last, text=last.text[:-1])
    parts: tuple[SpanPart, ...] = (top, mid, last)
    if issue == "relabel":
        source = replace(source, revision=2)
        parts = tuple(replace(p, source=source) for p in parts)
    result = span_choices(
        source,
        () if issue == "empty" else parts,
        QUERY,
        scope="v" if issue == "other" else "u",
        epoch=4 if issue == "cleared" else 3,
        known_rev=0 if issue == "old" else 2,
    )
    assert result.reason == reason
    assert result.short is result.long is None


def test_no_partial_choice() -> None:
    result = span_choices(SOURCE, PARTS, QUERY, scope="u", epoch=3, max_chars=len(BODY) - 1)
    assert result.reason == "budget_incomplete"
    assert result.short is None
    assert result.long
    assert result.long.location.excerpt == TEXT
    for query in ("无关", "背景"):
        missed = span_choices(SOURCE, PARTS, query, scope="u", epoch=3)
        assert not missed.short
        assert not missed.long
    source = replace(SOURCE, digest=bound_digest("u", "m", 1, BODY))
    full = span_choices(source, (SpanPart(source, 0, BODY, True),), QUERY, scope="u", epoch=3)
    assert full.reason == "no_safe_shortening"
    assert not full.short
    assert full.long
    with pytest.raises(SourceSpanError):
        bound_digest("u", "m", -1, "a")


def test_disambiguate_using_section() -> None:
    text = "表3 V1\r\n" + RATE + "\r\n表3 V2\r\n" + RATE + "另见附件。" + POST
    source = replace(SOURCE, digest=bound_digest("u", "m", 1, text))
    selected = span_choices(
        source, (SpanPart(source, 0, text, True),), "表3 V2 住宿上限", scope="u", epoch=3
    )
    assert selected.short
    loc = selected.short.location
    assert loc.excerpt == text[text.index("表3 V2") :]
    assert POST in loc.qualifiers
    assert loc.start == text.index("表3 V2")


def test_actual_add_chunks_with_mock_authorization(tmp_path: Path) -> None:
    policy = SearchPolicy(chunk_size=650, chunk_overlap=0, source_span=1)
    mem = CodingMemory(tmp_path / "m", policy=policy)
    middle = RATE + "说明。" * 212 + "原文。\n"
    text = "背景。" * 212 + PRE + "\n" + middle + POST + "背景。" * 220
    mid = message_id("u", "r", 0)
    digest = bound_digest("u", mid, 1, text)
    try:
        rev = mem.add("r", "u", "s", [SourceMessage("user", text)])
        mem.add("r", "v", "s", [SourceMessage("user", "未授权相邻材料。")])
        rows = mem.store.db.execute(
            "SELECT * FROM chunks WHERE user_id='u' ORDER BY start"
        ).fetchall()
        assert rev == 1
        assert len(rows) >= 3
        assert PRE in rows[0]["text"]
        assert RATE in rows[1]["text"]
        assert POST in rows[2]["text"]
        assert not locate_rewrites(
            mem.store.db, "u", {r["id"]: dict(r) for r in rows}, QUERY, known_rev=rev
        )
        source = SpanSource("u", mid, rev, digest, rev)
        parts = tuple(SpanPart(source, r["start"], r["text"], True) for r in rows)
        result = span_choices(source, parts, QUERY, scope="u", epoch=rev, max_chars=700)
        assert result.short
        assert result.short.location.excerpt == PRE + "\n" + middle + POST
        assert all("未授权" not in h.content for h in mem.search("未授权相邻材料", "u", 1))
    finally:
        mem.close()
