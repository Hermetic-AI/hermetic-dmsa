"""02 的共享读取上限、降级与最终预算回归。"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from dmsa.memory import CodingMemory, SearchPolicy
from dmsa.memory.coding.budget import estimate_tokens
from dmsa.memory.coding.models import SearchHit
from dmsa.memory.coding.recheck_lookup import SqliteRecheckLookup
from dmsa.memory.kernel.evidence_render import SEPARATOR
from dmsa.memory.kernel.recheck import (
    RecheckBudget,
    RecheckCandidate,
    RecheckDecision,
    RecheckKey,
    RecheckRow,
    RecheckTarget,
    lookup_once,
    plan_recheck,
)
from dmsa.memory.kernel.recheck_merge import recheck_candidates
from dmsa.memory.kernel.support_gate import GateResult
from dmsa.memory.kernel.support_recheck import CORRECTION, merge_fact_hits, recheck_stage
from tests.support_state_support import add, client, http_add, http_find
from tests.test_recheck_wiring import NO_FEATURES, chunk_of

TARGETS = tuple(RecheckTarget("reference", key) for key in ("alpha", "beta"))
POINTER = "北岸差旅额度详见修订 R7。"
RULE = "修订 R7：上限改为650元。"
QUERY = "北岸差旅额度"


@pytest.fixture
def mem(tmp_path: Path) -> Iterator[CodingMemory]:
    """每题独立临时库。"""
    m = CodingMemory(tmp_path / "db", policy=SearchPolicy(recheck=1, dense_weight=0))
    try:
        yield m
    finally:
        m.close()


def test_one_sql_one_row_shared(mem: CodingMemory) -> None:
    """B1 的两目标共享一次查询和一行额度，重复目标不能消耗第二份额度。"""
    for key in ("alpha", "beta"):
        add(mem, key, f"{key} reference note.")
    lookup = SqliteRecheckLookup(mem.store, "u")
    sql: list[str] = []
    mem.store.db.set_trace_callback(sql.append)
    try:
        out = lookup_once(
            lookup,
            RecheckDecision(
                "lookup",
                "reference",
                targets=TARGETS,
                limit=1,
                budget=RecheckBudget(max_candidates=1),
            ),
        )
        assert len(sql) == out.sql_count == 1
        assert len(out.rows) == out.returned_rows == 1
        assert out.rows[0].text == "alpha reference note."
        assert out.budget.max_sql == out.budget.max_candidates == 0
        again = lookup_once(
            lookup, RecheckDecision("lookup", "reference", targets=(TARGETS[0], *TARGETS))
        )
        assert len(sql) == 2
        assert again.targets == TARGETS
        assert len(again.rows) == 2
    finally:
        mem.store.db.set_trace_callback(None)


@pytest.mark.parametrize(
    "budget",
    [
        RecheckBudget(max_lookups=0),
        RecheckBudget(max_candidates=0),
        RecheckBudget(max_sql=0),
        RecheckBudget(max_targets=0),
        RecheckBudget(deadline=0),
    ],
)
def test_zero_budget(mem: CodingMemory, budget: RecheckBudget) -> None:
    """规划和执行两个入口均不能透支。"""
    assert not plan_recheck(QUERY, [RecheckCandidate("a", POINTER)], budget=budget).should_lookup
    out = lookup_once(
        SqliteRecheckLookup(mem.store, "u"),
        RecheckDecision("lookup", "test", targets=TARGETS, budget=budget),
        budget=RecheckBudget(),
    )
    assert not out.attempted
    assert out.sql_count == 0


def test_duplicate_port_is_bounded() -> None:
    """外部替身即使重复返回也只能取剩余额度，按原始行数收费。"""

    def repeated(*args: object, **kwargs: object) -> tuple[RecheckRow, ...]:
        assert kwargs["limit"] == 2
        return (RecheckRow("a", "alpha"),) * 5 + (RecheckRow("b", "beta"),)

    out = lookup_once(
        repeated,
        RecheckDecision("lookup", "test", targets=TARGETS, limit=8),
        budget=RecheckBudget(max_candidates=2),
    )
    assert out.returned_rows == 2
    assert len(out.rows) == 1
    assert out.budget.max_candidates == 0


def test_timeout_at_last_target(mem: CodingMemory) -> None:
    """模拟最后一行转换时到期，整批作废，不能迟到交付或重试。"""
    for key in ("alpha", "beta"):
        add(mem, key, key)
    lookup = SqliteRecheckLookup(mem.store, "u")
    convert = lookup._to_row
    now = [10.0]

    def delayed(raw: sqlite3.Row, target: RecheckTarget) -> RecheckRow:
        row = convert(raw, target)
        if row.key == "beta":
            now[0] += 1
        return row

    with patch.object(lookup, "_to_row", delayed), patch("time.monotonic", lambda: now[0]):
        out = lookup_once(
            lookup,
            RecheckDecision(
                "lookup", "test", targets=TARGETS, budget=RecheckBudget(deadline=10.01)
            ),
        )
    assert out.error == "TimeoutError"
    assert not out.rows
    assert out.budget.max_lookups == 0
    assert out.returned_rows == 2
    assert out.sql_count == 1
    assert len(lookup(TARGETS)) == 2


def test_cost_of_whole_response() -> None:
    """B1 原始输入和完整渲染恰好装下、少一字符、少一个 token。"""
    a = SearchHit("a", "a" * 95, 1)
    b = SearchHit("b", "b" * 45, 1)
    assert merge_fact_hits([a], [(CORRECTION, b)], 2, 100) == [b]
    a = SearchHit("a", "[source=a]\n[exception]\n说明", 1)
    b = SearchHit("b", "[source=b]\n[corrected]\n金额650元", 1)
    text = SEPARATOR.join([b.content, a.content])
    tokens = estimate_tokens(text)
    for chars, size, k, expected in (
        (len(text), tokens, 2, [b, a]),
        (len(text) - 1, tokens, 2, [b]),
        (len(text), tokens - 1, 2, [b]),
        (len(text), tokens, 1, [b]),
        (len(text), tokens, 0, []),
    ):
        assert merge_fact_hits([a], [(CORRECTION, b)], k, chars, size) == expected


def test_authorization_epoch_and_snapshot(mem: CodingMemory) -> None:
    """授权白名单先于 LIMIT，历史与清除代次彼此独立。"""
    add(mem, "pointer", POINTER)
    epoch = mem.store.revision("u")
    add(mem, "revision", RULE)
    old = chunk_of(mem, "pointer")
    new = chunk_of(mem, "revision")
    target = [RecheckTarget("pointer", "R7")]
    assert not SqliteRecheckLookup(mem.store, "u", epoch=epoch)(target)
    assert not SqliteRecheckLookup(mem.store, "u", allowed_ids=frozenset())(target)
    assert not SqliteRecheckLookup(mem.store, "u", allowed_ids=frozenset({new}))(
        target, known_rev=1
    )
    stage = recheck_stage(
        mem.store,
        "u",
        QUERY,
        {old: 1, new: 2},
        NO_FEATURES,
        GateResult(),
        policy=mem.policy,
        valid_at=None,
        known_rev=None,
        top_k=1,
        allowed_ids=frozenset({old}),
    )
    assert stage.report
    assert stage.report.outcome.returned_rows == 0
    assert set(stage.ranks) == {old}
    assert new not in json.dumps(stage.report.to_dict())


def test_existing_clause_outside_signal_window(mem: CodingMemory) -> None:
    """第九条已包含正确引用时也应跳过。"""
    pool = [RecheckCandidate("pointer", POINTER)]
    pool.extend(RecheckCandidate(str(i), "附件") for i in range(7))
    pool.append(RecheckCandidate("new", RULE))
    assert not plan_recheck(QUERY, pool).should_lookup
    assert not plan_recheck(
        QUERY, pool[:1], keys=[RecheckKey("pointer", "R7", revision=3)], known_rev=2
    ).should_lookup
    assert not plan_recheck(QUERY, [RecheckCandidate("a", "The box is labeled R7.")]).should_lookup


def test_invalid_revision_and_redacted_diagnostic(mem: CodingMemory) -> None:
    """失效、编号前缀碰撞和再次指向自己的来源均无收益。"""
    add(mem, "rule", RULE)
    add(mem, "other", "修订 R70：额度900元。")
    add(mem, "repeat", POINTER)
    mem.store.db.execute(
        "UPDATE chunks SET outcome='superseded' WHERE id=?", (chunk_of(mem, "rule"),)
    )
    report = recheck_candidates(
        QUERY, [RecheckCandidate("a", POINTER)], SqliteRecheckLookup(mem.store, "u")
    )
    assert not report.merge.added_ids
    assert report.merge.suppressed_ids
    raw = json.dumps(report.diagnostic([]), ensure_ascii=False)
    assert all(v not in raw for v in (QUERY, "R7", RULE, "900元"))


@pytest.mark.parametrize("case", ["linked", "missing", "cross", "future", "already"])
def test_http_revision(mem: CodingMemory, case: str) -> None:
    """只用双接口可达的五种分支。"""
    with client(mem) as http:
        http_add(http, "pointer", POINTER)
        if case != "missing":
            http_add(
                http,
                "rule",
                RULE if case != "already" else "修订 R7：北岸差旅额度为650元。",
                user="other" if case == "cross" else "u",
            )
        opts: dict[str, Any] = {"known_at_revision": 1} if case == "future" else {}
        with patch.object(
            SqliteRecheckLookup,
            "read_batch",
            autospec=True,
            side_effect=SqliteRecheckLookup.read_batch,
        ) as batch:
            result = http_find(http, QUERY, top_k=2 if case == "already" else 1, **opts)
        assert batch.call_count == (0 if case == "already" else 1)
        assert any("650元" in s for s in result) == (case in ("linked", "already"))


@pytest.mark.parametrize(
    ("suffix", "keep_general"), [("附录说明。", False), ("仅限工作日。", True)]
)
def test_no_room_cannot_restore_old(tmp_path: Path, suffix: str, keep_general: bool) -> None:
    """补回更正放不下时不能用旧值或更正的残句填空。"""
    policy = SearchPolicy(recheck=1, candidate_limit=1, neighbor_window=0, max_chars=190)
    m = CodingMemory(tmp_path / "db", policy=policy)
    try:
        with client(m) as http:
            http_add(http, "a", "国内出差，住宿上限为500元，后续以修订通知 R7 为准。")
            http_add(http, "b", "修订 R7：国内出差住宿上限改为650元。" + suffix * 18)
            answer = http_find(http, "国内出差，住宿上限为多少元？", top_k=1)
            assert answer == (
                ["国内出差，住宿上限为500元，后续以修订通知 R7 为准。"] if keep_general else []
            )
    finally:
        m.close()
