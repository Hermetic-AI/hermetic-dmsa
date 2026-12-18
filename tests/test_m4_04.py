"""M4 · 04 的实际 Add/Search 交付、写入摘要与跨片模块验收。"""

import re
from collections.abc import Iterator, Sequence
from dataclasses import replace
from pathlib import Path
from typing import cast

import pytest

from dmsa.memory import CodingMemory, SourceMessage
from dmsa.memory.coding.budget import estimate_tokens
from dmsa.memory.coding.ids import message_id
from dmsa.memory.coding.models import SearchHit, SearchPolicy
from dmsa.memory.coding.temporal import AsOf
from dmsa.memory.kernel.source_span import bound_digest, span_choices
from dmsa.memory.kernel.span_types import SpanLocation, SpanPart, SpanSource

LEFT = "背景。" * 64 + "北京四月。\n"
MIDDLE = "住宿上限为650元。" + "说明。" * 62 + "\n"
RIGHT = "培训除外。"
TEXT = LEFT + MIDDLE + RIGHT
QUERY = "北京四月住宿上限650元"
MID = message_id("u", "r", 0)
POLICY = SearchPolicy(chunk_size=200, chunk_overlap=0, source_span=1)
JOINT = replace(POLICY, evidence_sets=1)
ALL_ON = replace(JOINT, support_state=1, scope_revision=1, recheck=1)
RANGES = ((0, 198), (198, 395), (395, 400))


@pytest.fixture
def mem(tmp_path: Path) -> Iterator[CodingMemory]:
    """按 cross.py 真实写入，在另一个用户和同用户的其他仓库放置相似材料。"""
    memory = CodingMemory(tmp_path / "db", policy=POLICY)
    try:
        assert memory.add("r", "u", "s", [SourceMessage("user", TEXT)]) == 1
        for user, repo in (("other", ""), ("u", "other")):
            memory.add(
                "r",
                user,
                "s",
                [SourceMessage("user", TEXT.replace(RIGHT, "无权相邻材料。"))],
                repo=repo,
            )
        rows = memory.store.db.execute(
            "SELECT start,end,text FROM chunks WHERE user_id='u' ORDER BY start"
        ).fetchall()
        assert [tuple(row) for row in rows] == [(a, b, TEXT[a:b]) for a, b in RANGES]
        yield memory
    finally:
        memory.close()


def _complete(hits: Sequence[SearchHit], policy: SearchPolicy) -> None:
    assert len(hits) == 1
    content = hits[0].content
    head, body = content.split("\n", 1)
    assert f"message={MID} " in head
    match = re.search(r"chars=(\d+):(\d+)", head)
    assert match
    a, b = map(int, match.groups())
    assert (a, b) in {(192, 400), (0, 400)}
    assert body == TEXT[a:b]
    assert all(word in body for word in ("北京四月", "650元", "培训除外"))
    assert "无权相邻材料" not in content
    assert len(content) <= policy.max_chars
    assert estimate_tokens(content) <= policy.max_tokens


@pytest.mark.parametrize(
    "policy",
    [POLICY, JOINT, ALL_ON, replace(POLICY, max_chars=360)],
    ids=["04", "03-04", "all", "short-only"],
)
def test_search_three_chunks(mem: CodingMemory, policy: SearchPolicy) -> None:
    """不能在 top_k=1 只交中间片，预算仅够短档时仍须完整。"""
    _complete(mem.search(QUERY, "u", 1, policy=policy), policy)


@pytest.mark.parametrize("policy", [POLICY, JOINT])
@pytest.mark.parametrize("limit", ["chars", "tokens"])
def test_search_insufficient_budget(mem: CodingMemory, policy: SearchPolicy, limit: str) -> None:
    tight = replace(policy, max_chars=190) if limit == "chars" else replace(policy, max_tokens=120)
    assert not mem.search(QUERY, "u", 1, policy=tight)


@pytest.mark.parametrize(
    "fault", ["missing", "evicted", "bad_digest", "revision", "original", "offset"]
)
def test_search_damaged_source(mem: CodingMemory, fault: str) -> None:
    """在临时库精确破坏一处，确认其他候选不能把损坏的原件带回来。"""
    db = mem.store.db
    if fault == "missing":
        changed = db.execute("DELETE FROM chunks WHERE user_id='u' AND start=395")
    elif fault == "evicted":
        changed = db.execute(
            "UPDATE memory_stats SET evicted=1 WHERE user_id='u' AND chunk_id IN "
            "(SELECT id FROM chunks WHERE user_id='u' AND start=395)"
        )
    elif fault == "bad_digest":
        changed = db.execute("UPDATE source_bindings SET digest=? WHERE user_id='u'", ("a" * 64,))
    elif fault == "revision":
        changed = db.execute("UPDATE source_bindings SET revision=2 WHERE user_id='u'")
    elif fault == "original":
        changed = db.execute(
            "UPDATE messages SET content=? WHERE user_id='u'", (TEXT.replace("650", "950"),)
        )
    else:
        changed = db.execute("UPDATE chunks SET start=start-1 WHERE user_id='u' AND start=395")
    assert changed.rowcount == 1
    db.commit()
    assert not mem.search(QUERY, "u", 1)


def test_search_old_database(mem: CodingMemory, tmp_path: Path) -> None:
    """旧库只剩消息和切片。重开时不能从候选追填摘要或送出未核实的金额。"""
    db = mem.store.db
    db.execute("DELETE FROM source_bindings WHERE user_id='u'")
    db.commit()
    with_db = CodingMemory(tmp_path / "db", policy=POLICY)
    try:
        assert not with_db.search(QUERY, "u", 1)
        assert not with_db.store.db.execute(
            "SELECT 1 FROM source_bindings WHERE user_id='u'"
        ).fetchone()
    finally:
        with_db.close()


def test_search_history(mem: CodingMemory) -> None:
    assert not mem.search_as_of(QUERY, "u", 1, AsOf(revision=0)).hits
    mem.add("new", "u", "s", [SourceMessage("user", TEXT.replace("650", "930"))])
    _complete(mem.search_as_of(QUERY, "u", 1, AsOf(revision=1)).hits, POLICY)


def test_search_clear_in_flight(
    mem: CodingMemory, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    other = CodingMemory(tmp_path / "db", policy=POLICY)

    def clear(query: str) -> None:
        other.delete_scope("u")
        assert not other.store.db.execute(
            "SELECT 1 FROM source_bindings WHERE user_id='u'"
        ).fetchone()
        assert other.add("r", "u", "s", [SourceMessage("user", TEXT)]) > 1

    try:
        monkeypatch.setattr(mem.retriever, "query_vector", clear)
        assert not mem.search(QUERY, "u", 1)
        assert mem.store.revision("u") > 1
    finally:
        other.close()


def _source(mem: CodingMemory) -> SpanSource:
    """只使用 Add 事务的绑定值，绝不从返回候选计算期望摘要。"""
    row = mem.store.db.execute(
        "SELECT message_id,revision,digest FROM source_bindings WHERE user_id='u'"
    ).fetchone()
    assert row
    assert tuple(row) == (MID, 1, bound_digest("u", MID, 1, TEXT))
    return SpanSource("u", row[0], row[1], row[2], mem.store.revision("u"))


def test_authorized_options(mem: CodingMemory) -> None:
    """模块测试。乱序一致重叠只算一遍，必保区间与渲染开销可复核。"""
    source = _source(mem)
    parts = tuple(
        SpanPart(source, a, TEXT[a:b], True) for a, b in [(393, 400), (0, 200), (195, 398)]
    )

    def prefix(loc: SpanLocation) -> str:
        return f"[message={loc.source_id} chars={loc.start}:{loc.end}]\n[例外]\n"

    result = span_choices(source, parts, QUERY, scope="u", epoch=1, known_rev=1, prefix=prefix)
    assert result.short
    assert result.long
    for option, start in [(result.short, 192), (result.long, 0)]:
        loc = option.location
        assert loc.complete
        assert (loc.start, loc.end) == (start, 400)
        assert loc.required == ((192, 197), (198, 208), (395, 400))
        assert loc.target == (198, 208)
        assert loc.excerpt == TEXT[start:]
        assert option.rendered == prefix(loc) + TEXT[start:]
        assert option.chars == len(option.rendered)
        assert option.tokens == estimate_tokens(option.rendered)
    fallback = span_choices(source, parts, QUERY, scope="u", epoch=1, max_chars=207, prefix=prefix)
    assert fallback.short is None
    assert fallback.long == result.long


@pytest.mark.parametrize(
    "fault",
    [
        "implicit",
        "foreign",
        "missing",
        "revoked",
        "wrong_version",
        "epoch",
        "future",
        "overlap",
        "bad_digest",
        "old_db",
        "blank",
        "bool_version",
        "bool_epoch",
        "bad_flag",
        "malformed",
    ],
)
def test_reject_before_render(mem: CodingMemory, fault: str) -> None:
    """模拟 05 提供不合法输入。失败时不渲染，短长档均不可用。"""
    source = _source(mem)
    if fault == "bad_digest":
        source = replace(source, digest="f" * 64)
    elif fault == "old_db":
        source = replace(source, digest="")
    left = SpanPart(source, 0, LEFT, True)
    mid = SpanPart(source, 198, MIDDLE, True)
    right = SpanPart(source, 395, RIGHT, True)
    if fault == "implicit":
        right = SpanPart(source, 395, RIGHT)
    elif fault == "foreign":
        right = replace(right, source=replace(source, scope="u#other"))
    elif fault == "revoked":
        right = replace(right, revoked=True)
    elif fault == "wrong_version":
        right = replace(right, source=replace(source, revision=2))
    elif fault == "overlap":
        right = replace(right, start=394)
    elif fault == "bool_version":
        right = replace(right, source=replace(source, revision=True))
    elif fault == "bool_epoch":
        right = replace(right, source=replace(source, epoch=True))
    elif fault == "bad_flag":
        right = replace(right, revoked=cast(bool, None))
    parts: tuple[SpanPart, ...] = (left, mid, right)
    if fault == "missing":
        parts = (left, mid)
    elif fault == "blank":
        parts = (SpanPart(source, 0, "  ", True),)
    elif fault == "malformed":
        parts = (SpanPart(source, 0, "\ud800", True),)
    result = span_choices(
        source,
        parts,
        QUERY,
        scope="u",
        epoch=2 if fault == "epoch" else 1,
        known_rev=0 if fault == "future" else 1,
        prefix=lambda _: pytest.fail("非法材料进入渲染"),
    )
    assert result.reason != "ok"
    assert result.short is None
    assert result.long is None


@pytest.mark.parametrize("policy", [POLICY, JOINT, ALL_ON])
def test_search_exact_budget(mem: CodingMemory, policy: SearchPolicy) -> None:
    """按实际来源头核算。少一个字符或 token 时都不能截断末句。"""
    expected = (
        f"[request=r session=s message={MID} chars=192:400 role=user outcome=unknown]\n"
        + TEXT[192:]
    )
    n, k = len(expected), estimate_tokens(expected)
    exact = replace(policy, max_chars=n, max_tokens=k)
    _complete(mem.search(QUERY, "u", 1, policy=exact), exact)
    assert not mem.search(QUERY, "u", 1, policy=replace(exact, max_chars=n - 1))
    assert not mem.search(QUERY, "u", 1, policy=replace(exact, max_tokens=k - 1))


@pytest.mark.parametrize("denied_start", [0, 198, 395])
def test_reader_allowlist(mem: CodingMemory, denied_start: int) -> None:
    """内部 05 适配器检查。逐一剔除三片中的一片，不能返回任何档位。"""
    from dmsa.memory.coding.read_frame import ReadFrame
    from dmsa.memory.coding.source_choices import SourceChoices

    rows = {
        r["id"]: dict(r) for r in mem.store.db.execute("SELECT * FROM chunks WHERE user_id='u'")
    }
    frame = ReadFrame.begin(mem.store, "u", QUERY, POLICY, 1, None, None)
    frame.allowed_ids = frozenset(cid for cid, r in rows.items() if r["start"] != denied_start)
    admitted = {cid: r for cid, r in rows.items() if cid in frame.allowed_ids}
    assert len(admitted) == 2
    choices = SourceChoices(mem.store, frame).resolve(admitted, None)
    assert choices.keys() == admitted.keys()
    for option in choices.values():
        assert option.short is None
        assert option.long is None
