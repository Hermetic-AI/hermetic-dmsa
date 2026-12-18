"""原件定位联合回归：相邻句不能靠冠词和借来的限定抢走锚点。"""

import re
from pathlib import Path

import pytest

from dmsa.memory import CodingMemory, SourceMessage
from dmsa.memory.coding.models import SearchPolicy
from dmsa.memory.kernel.source_span import span_choices
from dmsa.memory.kernel.span_types import SpanPart, SpanSource

POLICY = SearchPolicy(scope_revision=1, support_state=1, recheck=1, evidence_sets=1, source_span=1)
QUERY = "Quote the full qualifier for late pickup."


def _bound(mem: CodingMemory, text: str) -> SpanSource:
    """只使用真实 Add 事务留下的原件绑定。"""
    assert mem.add("req", "u", "s", [SourceMessage("user", text)]) == 1
    row = mem.store.db.execute(
        "SELECT user_id,message_id,revision,digest FROM source_bindings WHERE user_id='u'"
    ).fetchone()
    assert row
    return SpanSource(row[0], row[1], row[2], row[3], mem.store.revision("u"))


@pytest.mark.parametrize(
    ("query", "before", "target", "after"),
    [
        (
            QUERY,
            "The yard is fenced.",
            "Late pickup is allowed only by prior arrangement.",
            "Visitors sign the register.",
        ),
        (
            QUERY,
            "The yard is fenced.",
            "Late pickup is allowed only with a signed pass.",
            "Visitors sign the register.",
        ),
        (
            "What is the rule for remote access?",
            "The lobby is open.",
            "Remote access requires a key only issued onsite.",
            "The gate is blue.",
        ),
    ],
)
def test_direct_subject(
    tmp_path: Path,
    query: str,
    before: str,
    target: str,
    after: str,
) -> None:
    """每组都检查真实定位目标及最终原文，不能靠整片回退伪装定位成功。"""
    text = " ".join((before, target, after))
    mem = CodingMemory(tmp_path / "db", policy=POLICY)
    try:
        source = _bound(mem, text)
        part = SpanPart(source, 0, text, True)
        choices = span_choices(source, (part,), query, scope="u", epoch=1, known_rev=1)
        assert choices.reason == "ok"
        assert choices.short
        loc = choices.short.location
        start = text.index(target)
        assert loc.target == (start, start + len(target))
        assert loc.complete
        assert loc.excerpt == target
        denied = span_choices(source, (part,), query, scope="foreign", epoch=1)
        assert denied.reason == "unauthorized"
        assert denied.short is None
        assert denied.long is None
        hits = mem.search(query, "u", 1)
        assert len(hits) == 1
        head, body = hits[0].content.split("\n", 1)
        offset = re.search(r"chars=(\d+):(\d+)", head)
        assert offset
        a, b = map(int, offset.groups())
        assert body == text[a:b]
        assert target in body
        assert (a, b) == (start, start + len(target))
        assert not mem.search(query, "foreign", 1)
        mem.store.db.execute("UPDATE source_bindings SET digest='bad' WHERE user_id='u'")
        mem.store.db.commit()
        assert not mem.search(query, "u", 1)
    finally:
        mem.close()


@pytest.mark.parametrize("repeat", [False, True])
def test_real_ambiguity(tmp_path: Path, repeat: bool) -> None:
    """两个主体都直接命中时，不能靠冠词、先后或重复次数选出一个。"""
    one = "Late pickup is allowed only by prior arrangement."
    two = one if repeat else "The late pickup is allowed only with a signed pass."
    text = one + " " + two
    mem = CodingMemory(tmp_path / "db", policy=POLICY)
    try:
        source = _bound(mem, text)
        choices = span_choices(
            source, (SpanPart(source, 0, text, True),), QUERY, scope="u", epoch=1
        )
        assert choices.reason == "ambiguous"
        assert choices.short is None
        assert choices.long is None
        assert not mem.search(QUERY, "u", 1)
    finally:
        mem.close()


def test_surrounding_limits(tmp_path: Path) -> None:
    """主题独立成句时保留前置适用条件和后置例外。"""
    text = "Only for members. Remote access costs 25 EUR. Except on holidays."
    mem = CodingMemory(tmp_path / "db", policy=POLICY)
    try:
        _bound(mem, text)
        hits = mem.search("What is the fee for remote access?", "u", 1)
        assert len(hits) == 1
        assert hits[0].content.partition("\n")[2] == text
    finally:
        mem.close()
