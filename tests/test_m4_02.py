"""M4 02 共享快照、一次预算和真实双接口更正回归。"""

from __future__ import annotations

import json
import sys
import time
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from dmsa.memory import CodingMemory, SearchPolicy
from dmsa.memory.coding import search_flow
from dmsa.memory.coding.budget import estimate_tokens
from dmsa.memory.coding.models import SearchHit
from dmsa.memory.coding.recheck_lookup import SqliteRecheckLookup
from dmsa.memory.kernel.recheck_types import RecheckBudget
from dmsa.memory.kernel.support_gate import GateResult
from dmsa.memory.kernel.support_recheck import CandidateSet, merge_fact_hits, recheck_stage
from tests.support_state_support import add, bodies, client, http_add
from tests.test_recheck_02_replay import (
    AMOUNT,
    CASES,
    EXPECTED,
    NEW,
    OLD,
    POINTER,
    RULE,
    Case,
    Q,
    arm,
    audit,
    request,
    summarize,
    timing,
)
from tests.test_recheck_wiring import NO_FEATURES, chunk_of


@pytest.fixture
def mem(tmp_path: Path) -> Iterator[CodingMemory]:
    """只操作本题临时库。"""
    m = CodingMemory(
        tmp_path / "db", policy=SearchPolicy(recheck=1, neighbor_window=0, dense_weight=0)
    )
    try:
        yield m
    finally:
        m.close()


def check(m: CodingMemory, ids: list[str], **kw: Any) -> CandidateSet:
    """复用 05 的阶段调用，没有请求外状态。"""
    return recheck_stage(
        m.store,
        "u",
        AMOUNT,
        {v: 1 - i * 0.01 for i, v in enumerate(ids)},
        NO_FEATURES,
        kw.pop("gate", GateResult()),
        policy=m.policy,
        valid_at="2026-01-01",
        known_rev=kw.pop("known_rev", None),
        top_k=1,
        **kw,
    )


@pytest.mark.parametrize(
    ("chars", "tokens", "fits"),
    [(190, 128, False), (320, 128, False), (190, 256, False), (320, 256, True)],
)
def test_http_default_width(tmp_path: Path, chars: int, tokens: int, *, fits: bool) -> None:
    """复放原 32 个附件反例，紧预算交空，足额逐字返回更正。"""
    full = NEW + "附录说明。" * 18
    case = Case("m4", OLD, full, AMOUNT, chars=chars)
    policy = SearchPolicy(
        recheck=1, neighbor_window=0, dense_weight=0, max_chars=chars, max_tokens=tokens
    )
    m = CodingMemory(tmp_path / "db", policy=policy)
    try:
        with client(m) as http:
            http_add(http, "a", OLD)
            http_add(http, "b", full)
            for i in range(32):
                http_add(http, f"d{i}", f"国内出差附件归档说明，第{i}份文件由文控部门保管。")
            with patch.object(
                SqliteRecheckLookup,
                "read_batch",
                autospec=True,
                side_effect=SqliteRecheckLookup.read_batch,
            ) as batch:
                hits = request(http, case)
            assert batch.call_count == 0
            assert bodies(hits) == ([full] if fits else [])
            text = "\n\n".join(h["content"] for h in hits)
            if fits:
                assert hits[0]["id"] == chunk_of(m, "b")
                assert "[request=b " in text
                assert f"chars=0:{len(full)} " in text
                assert len(text) > 190
                assert estimate_tokens(text) > 128
            assert len(text) <= chars
            assert estimate_tokens(text) <= tokens
    finally:
        m.close()


def test_http_real_lookup_and_prefix() -> None:
    """首轮只有引用；R70 不能挤掉 R7，完整条款必须实际交付。"""
    case = Case("m4", POINTER, RULE, Q)
    with arm(case, 1, True) as (_, http):
        http_add(http, "other", "修订 R70：上限改为900元。")
        with patch.object(
            SqliteRecheckLookup,
            "read_batch",
            autospec=True,
            side_effect=SqliteRecheckLookup.read_batch,
        ) as batch:
            assert bodies(request(http, case)) == [RULE]
        assert batch.call_count == 1


def test_shared_budget_across_branches(mem: CodingMemory) -> None:
    """同一次 Search 即使两个分支都持有最初预算，也只消费一次。"""
    add(mem, "a", "项目金额见修订 R7，例外 E8。")
    add(mem, "b", RULE)
    add(mem, "c", "例外 E8：冬季额度为720元。")
    p = chunk_of(mem, "a")
    budget = RecheckBudget(max_candidates=1, deadline=time.monotonic() + 2)
    branch = replace(budget)
    first = check(mem, [p], budget=budget)
    second = check(mem, [p], budget=branch)
    assert first.report
    assert second.report
    assert first.report.outcome.sql_count == 1
    assert first.report.outcome.returned_rows == 1
    assert first.report.outcome.budget.max_lookups == 0
    assert not second.report.outcome.attempted
    assert second.report.outcome.sql_count == 0


@pytest.mark.parametrize(
    "failure",
    [
        "missing",
        "revoked",
        "denied",
        "foreign",
        "future",
        "expired",
        "deadline",
        "dropped",
        "zero",
        "superseded",
        "wrong_key",
    ],
)
def test_missing_authoritative_revision_never_restores_old(mem: CodingMemory, failure: str) -> None:
    """带旧金额且明确以后续修订为准，失败时不能把该旧金额作为当前依据。"""
    add(mem, "a", OLD)
    a = chunk_of(mem, "a")
    args: dict[str, Any] = {}
    if failure != "missing":
        add(
            mem,
            "b",
            NEW.replace("R7", "R70") if failure == "wrong_key" else NEW,
            user="other" if failure == "foreign" else "u",
        )
    if failure == "denied":
        args["allowed_ids"] = frozenset({a})
    elif failure == "future":
        args["known_rev"] = 1
    elif failure == "expired":
        changed = mem.store.db.execute(
            "UPDATE temporal_facts SET valid_until='2026-01-01' WHERE user_id='u' AND revision=2"
        )
        assert changed.rowcount > 0
    elif failure == "deadline":
        args["budget"] = RecheckBudget(deadline=time.monotonic() - 1)
    elif failure == "zero":
        args["budget"] = RecheckBudget(max_candidates=0)
    elif failure == "dropped":
        args["gate"] = GateResult(frozenset({chunk_of(mem, "b")}))
    elif failure == "superseded":
        mem.store.db.execute(
            "UPDATE chunks SET outcome='superseded' WHERE id=?", (chunk_of(mem, "b"),)
        )
    elif failure == "revoked":
        from dmsa.memory.adapters.fact_supersede import revoke

        row = mem.store.db.execute(
            "SELECT mid,body FROM temporal_facts WHERE revision=2"
        ).fetchone()
        revoke(mem.store.db, "u", row["mid"], row["body"], decided_by="test", revision=3)
    if failure in {"revoked", "expired", "superseded", "future", "dropped", "denied"}:
        b = chunk_of(mem, "b")
        present = check(mem, [a, b], **args)
        assert not present.ranks
        assert not merge_fact_hits(
            [SearchHit(a, OLD, 1), SearchHit(b, NEW, 1)], present.extra_hits, 2, 500
        )
    result = check(mem, [a], **args)
    assert result.report
    assert not result.report.merge.added_ids
    assert not result.ranks
    assert not merge_fact_hits([SearchHit(a, OLD, 1)], result.extra_hits, 1, 500)


def test_first_pass_sufficient_and_scope(mem: CodingMemory) -> None:
    """首轮已有完整更正不消耗额度，空授权及早退不得放行迟来的来源。"""
    add(mem, "a", OLD)
    add(mem, "b", NEW)
    a, b = chunk_of(mem, "a"), chunk_of(mem, "b")
    valid = check(mem, [a, b], allowed_ids=frozenset({a, b}), epoch=mem.store.revision("u"))
    assert valid.report
    assert not valid.report.outcome.attempted
    assert list(valid.ranks) == [b]
    empty = check(mem, [a, b], allowed_ids=frozenset())
    assert not empty.ranks
    assert not merge_fact_hits([SearchHit(b, NEW, 1)], empty.extra_hits, 1, 500)


@pytest.mark.parametrize("during", ["clear", "timeout"])
def test_changed_during_gate(mem: CodingMemory, during: str) -> None:
    """在补回核验阶段跨代或超时，保留已耗额度，绝不交付旧值。"""
    add(mem, "a", OLD)
    add(mem, "b", NEW)
    a, b = chunk_of(mem, "a"), chunk_of(mem, "b")
    epoch = mem.store.revision("u")
    clock = [10.0]

    def block(*args: Any, **kwargs: Any) -> GateResult:
        if during == "clear":
            mem.delete_scope("u")
        else:
            clock[0] += 1
        return GateResult()

    with (
        patch("dmsa.memory.kernel.support_recheck.policy_gate", block),
        patch("time.monotonic", lambda: clock[0]),
    ):
        result = check(mem, [a], epoch=epoch, budget=RecheckBudget(deadline=10.05))
    assert not result.ranks
    assert not merge_fact_hits(
        [SearchHit(a, OLD, 1), SearchHit(b, NEW, 1)], result.extra_hits, 2, 500
    )
    assert result.report
    assert result.report.outcome.sql_count == 1
    assert result.report.outcome.budget.max_lookups == 0
    assert result.report.outcome.error == (
        "TimeoutError" if during == "timeout" else "EpochChanged"
    )
    assert not result.report.outcome.rows


def paired(case: Case) -> dict[str, Any]:
    """等行数同过滤复放。两臂走相同入口，只有加宽臂的读取额度置零。"""
    with arm(case, case.width, True) as rule:
        measured = audit(rule, case)
        width = case.width + measured["diag"]["outcome"]["returned_rows"]
        with arm(case, width, True) as wide:
            baseline = audit(wide, case, disable=True)
            assert baseline["rows"] == measured["rows"]
            group = {"rule": rule[1], "wide": wide[1]}

            def stage(*args: Any, **kwargs: Any) -> CandidateSet:
                if args[0] is wide[0].store:
                    kwargs["budget"] = replace(kwargs["budget"], max_lookups=0)
                return recheck_stage(*args, **kwargs)

            with patch.object(search_flow, "recheck_stage", stage):
                timing(group, case, 3)
                samples = timing(group, case, 31)
            records = {"rule": measured, "wide": baseline}
            expected = EXPECTED.get(case.name, POINTER)
            for name, record in records.items():
                record["ms"] = samples[name]
                record["pass"] = record["body"] == ([expected] if expected else [])
            diff = int(measured["pass"]) - int(baseline["pass"])
            return {
                "case": case.name,
                "arms": records,
                "vs": {"rule": "T", "wide": {-1: "L", 0: "T", 1: "W"}[diff]},
            }


if __name__ == "__main__":
    results = [paired(case) for case in CASES]
    sys.stdout.write(
        json.dumps({"summary": summarize(results), "results": results}, ensure_ascii=False)
    )
