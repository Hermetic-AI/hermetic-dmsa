"""方向 04 的 D1、原件验证与归一化回归，不借用其他方向的题库。"""

import re
from pathlib import Path

import pytest

from dmsa.memory import CodingMemory, SourceMessage
from dmsa.memory.coding.ids import message_id
from dmsa.memory.coding.models import SearchPolicy
from dmsa.memory.kernel.source_span import SpanAnchor, digest_text, locate_span
from dmsa.memory.kernel.span_boundaries import normalized_spans
from dmsa.memory.kernel.support_locate import _anchor, locate_rewrites

OLD = "2025年4月北京住宿上限为500元。"
NEW = "2026年4月北京住宿上限为650元。"
QUERY = "2026年4月北京住宿上限是多少"


@pytest.mark.parametrize(
    ("other", "answer", "query"),
    [
        (OLD, NEW, QUERY),
        (NEW.replace("4月", "10月"), NEW, QUERY),
        (NEW.replace("北京", "上海"), NEW, QUERY),
        (
            NEW.replace("北京", "乙公司"),
            NEW.replace("北京", "甲公司"),
            QUERY.replace("北京", "甲公司"),
        ),
        (NEW.replace("元", "美元"), NEW, "北京住宿650元"),
        (NEW, NEW.replace("元", "美元"), "美元住宿上限"),
        ("补助 100 USD。", "补助 100 EUR。", "补助 100 EUR"),
        ("表 12 V1 可报销。", "表 12 V2 可报销。", "表 12 V2 可报销"),
        ("第一章\n住宿上限为500元。", "第二章\n住宿上限为650元。", "第二章住宿上限"),
        ("培训可报销。", "培训不得报销。", "培训不得报销"),
        (OLD, NEW.replace("4月", "四月"), "2026 年 4 月北京住宿"),
        (OLD, "２０２６年４月北京住宿上限为６５０元。", QUERY),
    ],
)
@pytest.mark.parametrize("reverse", [False, True])
def test_constraints(other: str, answer: str, query: str, reverse: bool) -> None:
    text = "\n".join([answer, other] if reverse else [other, answer])
    assert _anchor(text, query) == answer.splitlines()[-1]


@pytest.mark.parametrize(
    "text",
    [
        OLD + OLD,
        NEW + NEW.replace("650", "750"),
        OLD + NEW.replace("北京", "上海"),
        OLD + OLD.replace("2025", "2024"),
    ],
)
def test_no_guess(text: str) -> None:
    assert not _anchor(text, QUERY)


@pytest.mark.parametrize(
    ("length", "reverse"),
    [
        (38, False),
        (599, False),
        (600, True),
        (601, False),
        (638, False),
        (638, True),
    ],
)
def test_actual_threshold(tmp_path: Path, length: int, reverse: bool) -> None:
    first, second = (NEW, OLD) if reverse else (OLD, NEW)
    text = first + ("背景。" * 201)[603 - length + len(first + second) :] + second
    assert len(text) == length
    mem = CodingMemory(tmp_path / "m", policy=SearchPolicy(source_span=1))
    try:
        mem.add("r", "u", "s", [SourceMessage("user", text)])
        hits = mem.search(QUERY, "u", 3)
        assert len(hits) == 1
        head, body = hits[0].content.split("\n", 1)
        assert message_id("u", "r", 0) in head
        match = re.search(r"chars=(\d+):(\d+)", head)
        assert match
        start, end = map(int, match.groups())
        assert text[start:end] == body
        assert body == (text if length <= 600 else NEW)
    finally:
        mem.close()


@pytest.mark.parametrize(
    ("raw", "needle"),
    [
        ("🌍ＡＢＣ Ｃａｆｅ\u0301", "🌍abc café"),
        ("🧪ﬃ Straße", "🧪ffi STRASSE"),
        ("Ａ。\r\nＢ。", "a。\nb。"),
        ("a\u0300 🦋 ２０２６年", "à 🦋 2026年"),
        ("ßﬃ", "ssffi"),
    ],
)
def test_normalized_coordinates(raw: str, needle: str) -> None:
    prefix = "🧪ﬃße\u0301。\r\n"
    text = prefix + raw + "。\n" + "背景。" * 60
    start = len(prefix)
    assert (start, start + len(raw)) in normalized_spans(text, needle)
    result = locate_span(
        text,
        source_id="m",
        revision=1,
        digest=digest_text(text),
        anchor=SpanAnchor(quote=needle),
        max_chars=60,
    )
    assert result.complete
    assert result.start == start
    assert result.excerpt == text[result.start : result.end]
    assert raw in result.excerpt


def test_partial_expansion_and_missing_hint() -> None:
    assert not normalized_spans("ﬃ", "fi")
    assert not normalized_spans("ß", "s")
    assert not normalized_spans("ß", "")
    for anchor in (SpanAnchor(NEW, heading_hint="会展"), SpanAnchor(NEW, qualifiers=("培训除外",))):
        assert not locate_span(
            NEW, source_id="m", revision=1, digest=digest_text(NEW), anchor=anchor, max_chars=100
        ).complete


@pytest.mark.parametrize(
    "change",
    [
        "candidate",
        "both",
        "original",
        "invalid_timestamp",
        "digest",
        "empty",
        "version",
        "stats",
        "known",
        "other",
        "offset",
        "identity",
        "revoked",
        "multiple",
        "skip",
        "start",
        "scope",
    ],
)
def test_independent_integrity(tmp_path: Path, change: str) -> None:
    text = NEW + "背景。" * 200
    mem = CodingMemory(tmp_path / "m")
    try:
        items = [SourceMessage("user", text)]
        if change == "multiple":
            items.append(SourceMessage("user", "同一请求里另一个不可读的附件。"))
        mem.add("r", "u", "s", items)
        db = mem.store.db
        row = dict(db.execute("SELECT * FROM chunks WHERE ordinal=0").fetchone())
        cid = row["id"]
        rows = {cid: row}
        if change != "multiple":
            assert locate_rewrites(db, "u", rows, QUERY, known_rev=1)[cid] == (0, len(NEW), NEW)
        if change in {"candidate", "both", "original"}:
            altered = text.replace("650", "600")
            if change != "original":
                row["text"] = altered
            if change == "both":
                db.execute("UPDATE chunks SET text=?", (altered,))
            if change != "candidate":
                db.execute("UPDATE messages SET content=?", (altered,))
        elif change in {"digest", "empty"}:
            db.execute(
                "UPDATE requests SET payload_hash=?", ("0" * 64 if change == "digest" else "",)
            )
        elif change == "invalid_timestamp":
            db.execute("UPDATE messages SET timestamp=-1")
        elif change == "version":
            db.execute("UPDATE requests SET revision=2")
        elif change == "stats":
            db.execute("DELETE FROM memory_stats")
        elif change == "revoked":
            db.execute("UPDATE memory_stats SET evicted=1")
        elif change == "offset":
            db.execute("UPDATE chunks SET end=end-1")
        elif change == "identity":
            row["message_id"] = "different"
        elif change == "scope":
            row["user_id"] = "v"
        elif change == "start":
            row["start"] = 1
        skip = frozenset({cid}) if change == "skip" else frozenset()
        assert not locate_rewrites(
            db,
            "v" if change == "other" else "u",
            rows,
            QUERY,
            known_rev=0 if change == "known" else None,
            skip=skip,
        )
    finally:
        mem.close()


def test_rate_first_line_is_not_a_title() -> None:
    assert _anchor(NEW[:-1] + "\r\n" + OLD[:-1], QUERY) == NEW[:-1]
    assert _anchor(OLD[:-1] + "\r\n" + NEW[:-1], QUERY) == NEW[:-1]


def test_heading_cannot_override_local_year() -> None:
    assert not _anchor("# 2026年4月北京\n" + OLD + "交通费另计。", QUERY)


def test_exception_query_keeps_main_clause() -> None:
    text = "住宿上限为650元。培训除外。"
    result = locate_span(
        text + "附录。" * 20,
        source_id="m",
        revision=1,
        digest=digest_text(text + "附录。" * 20),
        anchor=SpanAnchor("培训除外"),
        max_chars=30,
    )
    assert result.excerpt == text


def test_joint_delivery_keeps_restriction(tmp_path: Path) -> None:
    """当前 03+04 双开时也须同时交付正确年份与例外。"""
    body = NEW + "培训除外。"
    text = OLD + "背景。" * 200 + body
    mem = CodingMemory(tmp_path / "m", policy=SearchPolicy(source_span=1, evidence_sets=1))
    try:
        mem.add("r", "u", "s", [SourceMessage("user", text)])
        hit = mem.search(QUERY, "u", 1)[0]
        head, excerpt = hit.content.split("\n", 1)
        assert excerpt == body
        assert f"chars={text.index(NEW)}:{len(text)}" in head
    finally:
        mem.close()


def test_heading_hint_respects_version_boundaries() -> None:
    text = "表3 V20\n" + NEW + "\n表3 V2\n" + NEW
    loc = locate_span(
        text,
        source_id="m",
        revision=1,
        digest=digest_text(text),
        anchor=SpanAnchor(NEW, heading_hint="表3 V2"),
        max_chars=35,
    )
    assert loc.complete
    assert loc.excerpt == "表3 V2\n" + NEW
