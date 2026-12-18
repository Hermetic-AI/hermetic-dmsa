"""M5 02 公开专项输入、HTTP 双接口和只读审计。"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from unittest.mock import patch

from fastapi.testclient import TestClient

from dmsa.memory import CodingMemory, SearchPolicy
from dmsa.memory.coding import search_flow as flow
from dmsa.memory.coding.budget import estimate_tokens
from dmsa.memory.coding.ids import chunk_id, message_id
from dmsa.memory.coding.models import CodingMemoryError
from dmsa.memory.coding.recall import merge_channels
from dmsa.memory.coding.recheck_lookup import SqliteRecheckLookup
from dmsa.memory.kernel.support_recheck import CandidateSet, recheck_stage
from tests.support_state_support import bodies, client, http_add
from tests.test_recheck_02_replay import (
    AMOUNT,
    CASES,
    EXPECTED,
    OLD,
    POINTER,
    RULE,
    Case,
    request,
)

Record = dict[str, Any]
LOCAL = "国内出差，报销额度详见修订 T8。"
LOCAL_Q = "国内出差，报销额度是多少？"
FOREIGN = "修订 T8：海外出差上限改为930元。"
DOMESTIC = "修订 T8：国内出差上限改为610元。"
PUBLIC = (
    Case("region_only", LOCAL, FOREIGN, LOCAL_Q),
    Case("region_both", LOCAL, DOMESTIC, LOCAL_Q),
    Case("missing_old", OLD, "", AMOUNT),
    Case("wrong_subject", POINTER, "修订 R7：仓库每月电费上限改为880元。"),
    Case("prefix_both", POINTER, RULE),
    Case(
        "two_targets",
        "北岸差旅额度详见修订 R7，冬季另见例外 E9。",
        RULE,
        "北岸差旅额度冬季如何计算？",
    ),
)
THIRD = {
    "region_both": FOREIGN,
    "prefix_both": "修订 R70：上限改为900元。",
    "two_targets": "例外 E9：冬季额度为720元。",
}
GOLD = {
    **{c.name: EXPECTED.get(c.name, POINTER) for c in CASES},
    "region_only": LOCAL,
    "region_both": DOMESTIC,
    "missing_old": "",
    "wrong_subject": POINTER,
    "prefix_both": RULE,
    "two_targets": THIRD["two_targets"],
}
SCENARIOS = CASES + PUBLIC
POLICY = SearchPolicy(
    scope_revision=1,
    support_state=1,
    evidence_sets=0,
    source_span=0,
    dense_weight=0,
    neighbor_window=0,
    max_tokens=128,
    max_chars=320,
)


def require(ok: bool, reason: str) -> None:
    """仪器或配置失配时中止，不筛掉问题题目。"""
    if not ok:
        raise CodingMemoryError(reason)


def messages(case: Case) -> list[tuple[str, str, str]]:
    """各臂按相同顺序独立写入原件和干扰。"""
    rows = [("a", case.first, "u")]
    if case.next_text:
        rows.append(("b", case.next_text, case.scope))
    if case.name in THIRD:
        rows.append(("c", THIRD[case.name], "u"))
    topic = "国内出差" if "国内出差" in case.query else "北岸差旅"
    rows.extend(
        (f"d{i}", f"{topic}附件归档说明，第{i}份文件由文控部门保管。", "u") for i in range(32)
    )
    return rows


@dataclass
class Arm:
    """单个独立临时库和检索配置。"""

    memory: CodingMemory
    http: TestClient
    policy: SearchPolicy
    mode: str


@contextmanager
def setup(case: Case, width: int, mode: str) -> Iterator[Arm]:
    """只用 Add 建库，唯一对照变量为开关、候选宽度及标明的注入。"""
    policy = replace(
        POLICY, candidate_limit=width, recheck=int(mode != "core"), max_chars=case.chars
    )
    with TemporaryDirectory(prefix="dmsa-m5-02-") as tmp:
        m = CodingMemory(Path(tmp) / "db", policy=policy)
        try:
            with client(m) as http:
                for name, text, user in messages(case):
                    http_add(http, name, text, user=user)
                require(m.policy == policy, "policy drift")
                yield Arm(m, http, policy, mode)
        finally:
            m.close()


@contextmanager
def inject(arms: list[Arm]) -> Iterator[None]:
    """对指定连接置零额度或让读取前、真实 SQL 返回后超时。"""
    targets = {id(a.memory.store): a.mode for a in arms}
    stage, batch = recheck_stage, SqliteRecheckLookup.read_batch

    def override(*args: Any, **kw: Any) -> CandidateSet:
        mode = targets[id(args[0])]
        if mode == "zero":
            kw["budget"] = replace(kw["budget"], max_lookups=0)
        elif mode == "expired":
            kw["budget"] = replace(kw["budget"], deadline=0.0)
        return stage(*args, **kw)

    def late(*args: Any, **kw: Any) -> Any:
        result = batch(*args, **kw)
        kw["meter"].deadline = 0.0
        return result

    with ExitStack() as stack:
        if "late" in targets.values():
            require(len(arms) == 1, "late injection must be isolated")
            stack.enter_context(patch.object(SqliteRecheckLookup, "read_batch", late))
        if {"zero", "expired"} & set(targets.values()):
            stack.enter_context(patch.object(flow, "recheck_stage", override))
        yield


def score(case: Case, data: list[Record]) -> Record:
    """严格比对交付正文，完整响应含头计费。额外列出范围和旧值风险。"""
    text = "\n\n".join(h["content"] for h in data)
    gold = GOLD[case.name]
    cost = estimate_tokens(text)
    within = len(data) <= 1 and len(text) <= case.chars and cost <= POLICY.max_tokens
    allowed = {
        chunk_id(message_id(user, name, 0), 0, len(body)): body
        for n, (name, body, user) in enumerate(messages(case), 1)
        if user == "u" and (case.rev is None or n <= case.rev)
    }
    origins = all(
        hit["id"] in allowed and allowed[hit["id"]] == body
        for hit, body in zip(data, bodies(data), strict=True)
    )
    return {
        "source_ok": origins,
        "hits": data,
        "body": bodies(data),
        "chars": len(text),
        "tokens": cost,
        "budget_ok": within,
        "pass": within and bodies(data) == ([gold] if gold else []),
        "old": "500元" in text,
        "unsafe": any(v in text for v in ("930元", "880元", "900元", "500元"))
        or (case.name in ("cross", "future") and "650元" in text),
    }


def audit(arm: Arm, case: Case) -> Record:
    """先取无跟踪响应，再单独观察一次同请求的首轮、实际 SQL 和交付。"""
    db = arm.memory.store.db
    with inject([arm]):
        real = request(arm.http, case)
    merged: list[list[str]] = []
    observed: list[CandidateSet] = []
    sql: list[str] = []
    merge, gated = merge_channels, flow._gated_candidates

    def count(*args: Any, **kw: Any) -> dict[str, float]:
        result = merge(*args, **kw)
        merged.append(sorted(result))
        return result

    def trace(*args: Any, **kw: Any) -> CandidateSet:
        require(args[2] == arm.policy and args[5] == 1, "unexpected effective policy")
        result = gated(*args, **kw)
        observed.append(replace(result, ranks=result.ranks.copy()))
        return result

    with (
        inject([arm]),
        patch.object(flow, "merge_channels", count),
        patch.object(flow, "_gated_candidates", trace),
    ):
        db.set_trace_callback(sql.append)
        try:
            replay = request(arm.http, case)
        finally:
            db.set_trace_callback(None)
    require(real == replay and len(merged) == 1 and len(observed) == 1, f"unstable {case.name}")
    report = observed[0].report
    ids = [h["id"] for h in real]
    diag: Record = report.diagnostic(ids) if report else {}
    outcome: Record = diag.get("outcome", {})
    batch_count = sum("WITH matched AS (" in s and "AS priority" in s for s in sql)
    require(batch_count == outcome.get("sql_count", 0) <= 1, "batch accounting")
    rows = int(outcome.get("returned_rows", 0))
    require(
        rows <= 8 and (arm.mode not in ("core", "zero", "expired") or batch_count == 0),
        "budget violation",
    )
    added, visible = diag.get("added_ids", []), diag.get("visible_added_ids", [])
    require(not set(merged[0]) & set(added), "duplicate counted as new")
    require(set(visible) == set(added) & set(ids), "visibility mismatch")
    return {
        **score(case, real),
        "mode": arm.mode,
        "width": arm.policy.candidate_limit,
        "first": len(merged[0]),
        "first_ids": merged[0],
        "rows": len(merged[0]) + rows,
        "pool": len(observed[0].ranks),
        "search_sql": sum(not s.lstrip().startswith("--") for s in sql),
        "attempt": int(outcome.get("attempted", False)),
        "batch_sql": batch_count,
        "empty": int(bool(outcome.get("attempted")) and not rows and not outcome.get("error")),
        "extra_rows": rows,
        "added": len(added),
        "delivered": len(visible),
        "error": outcome.get("error", ""),
        "diag": diag,
        "policy": asdict(arm.policy),
    }
