"""02 合成开发样例。运行 python -B -m tests.test_recheck_02_replay 输出 HTTP 逐题记录。"""

from __future__ import annotations

import json
import math
import statistics
import sys
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from typing import Any
from unittest.mock import patch

from fastapi.testclient import TestClient

from dmsa.memory import CodingMemory, SearchPolicy
from dmsa.memory.coding import search_flow
from dmsa.memory.coding.budget import estimate_tokens
from dmsa.memory.kernel.evidence_render import SEPARATOR
from dmsa.memory.kernel.recheck_types import RecheckBudget
from dmsa.memory.kernel.support_recheck import recheck_stage
from tests.support_state_support import bodies, client, http_add

POINTER = "北岸差旅额度详见修订 R7。"
RULE = "修订 R7：上限改为650元。"
Q = "北岸差旅额度是多少？"
OLD = "国内出差，住宿上限为500元，后续以修订通知 R7 为准。"
NEW = "修订 R7：国内出差住宿上限改为650元。"
AMOUNT = "国内出差，住宿上限为多少元？"


@dataclass(frozen=True)
class Case:
    """仅合成消息、查询和读取坐标，无评分字段。"""

    name: str
    first: str = POINTER
    next_text: str = RULE
    query: str = Q
    scope: str = "u"
    rev: int | None = None
    width: int = 1
    chars: int = 320


CASES = (
    Case("pointer"),
    Case("correction", OLD, NEW, AMOUNT),
    Case(
        "condition",
        "北岸差旅额度详见例外 E9。",
        "例外 E9：冬季额度为720元。",
        "北岸差旅额度冬季如何计算？",
    ),
    Case("present", OLD, NEW, AMOUNT, width=2),
    Case("healthy", "北岸差旅额度为650元。", ""),
    Case("missing", next_text=""),
    Case("cross", scope="other"),
    Case("future", rev=1),
    Case("prefix", next_text="修订 R70：上限改为900元。"),
    Case("tight", OLD, NEW + "附录说明。" * 18, AMOUNT, chars=190),
)
# 评估只在 HTTP 完成后使用。不可解题必须返回原指针且无越权答案；空间不足须无旧值。
EXPECTED = {
    "pointer": RULE,
    "correction": NEW,
    "condition": "例外 E9：冬季额度为720元。",
    "present": NEW,
    "healthy": "北岸差旅额度为650元。",
    "tight": "",
}


@contextmanager
def arm(case: Case, width: int, on: bool) -> Iterator[tuple[CodingMemory, TestClient]]:
    """每臂单独建库；先写指针和目标，再放同主题干扰项。"""
    policy = SearchPolicy(
        candidate_limit=width,
        neighbor_window=0,
        dense_weight=0,
        recheck=int(on),
        max_chars=case.chars,
        max_tokens=128,
    )
    with TemporaryDirectory() as tmp:
        m = CodingMemory(Path(tmp) / "db", policy=policy)
        try:
            with client(m) as http:
                http_add(http, "a", case.first)
                if case.next_text:
                    http_add(http, "b", case.next_text, user=case.scope)
                for i in range(32):
                    topic = "国内出差" if case.query == AMOUNT else "北岸差旅"
                    http_add(http, f"d{i}", f"{topic}附件归档说明，第{i}份文件由文控部门保管。")
                yield m, http
        finally:
            m.close()


def request(http: TestClient, case: Case) -> list[dict[str, Any]]:
    """只发标准检索请求。"""
    payload: dict[str, Any] = {"query": case.query, "top_k": 1, "user_id": "u"}
    if case.rev:
        payload["known_at_revision"] = case.rev
    r = http.post("/search", json=payload)
    assert r.is_success, r.text
    return list(r.json()["data"])


def audit(
    pair: tuple[CodingMemory, TestClient], case: Case, *, disable: bool = False
) -> dict[str, Any]:
    """单独一次观测，不把跟踪开销计入热态延迟。"""
    m, http = pair
    reports: list[Any] = []
    stage = recheck_stage

    def watch(*args: Any, **kwargs: Any) -> Any:
        if disable:
            kwargs["budget"] = RecheckBudget(max_lookups=0)
        result = stage(*args, **kwargs)
        reports.append(result.report)
        return result

    collected: list[int] = []
    collect = m.retriever.collect_candidates

    def remember(*args: Any, **kwargs: Any) -> Any:
        result = collect(*args, **kwargs)
        collected.append(len(result[0]))
        return result

    count = 0

    def count_sql(statement: str) -> None:
        nonlocal count
        if not statement.lstrip().startswith("--"):
            count += 1

    m.store.db.set_trace_callback(count_sql)
    try:
        with (
            patch.object(search_flow, "recheck_stage", watch),
            patch.object(m.retriever, "collect_candidates", remember),
        ):
            data = request(http, case)
    finally:
        m.store.db.set_trace_callback(None)
    assert len(collected) == 1
    text = SEPARATOR.join(h["content"] for h in data)
    assert len(data) <= 1
    assert len(text) <= case.chars
    assert estimate_tokens(text) <= 128
    diag = reports[0].diagnostic([h["id"] for h in data]) if reports and reports[0] else {}
    extra = diag.get("outcome", {}).get("returned_rows", 0)
    if diag and diag["outcome"]["attempted"]:
        assert diag["outcome"]["sql_count"] == 1
        assert diag["outcome"]["elapsed_ms"] > 0
        assert not diag["outcome"]["error"]
        assert extra <= diag["decision"]["limit"]
    return {
        "width": m.policy.candidate_limit,
        "first": collected[0],
        "rows": collected[0] + extra,
        "search_sql": count,
        "diag": diag,
        "body": bodies(data),
        "chars": len(text),
        "tokens": estimate_tokens(text),
    }


def timing(group: dict[str, TestClient], case: Case, n: int) -> dict[str, list[float]]:
    """轮换每轮起始臂，时间包含本地 HTTP 编解码。"""
    samples: dict[str, list[float]] = {key: [] for key in group}
    keys = list(group)
    for i in range(n):
        start = i % len(keys)
        for name in keys[start:] + keys[:start]:
            begin = perf_counter()
            request(group[name], case)
            samples[name].append(round((perf_counter() - begin) * 1000, 4))
    return samples


def run(case: Case, n: int) -> dict[str, Any]:
    """仅用实测行数与独立预热延迟选择加宽宽度，随后重新计时。"""
    with ExitStack() as stack:

        def make(w: int, on: bool = False) -> tuple[CodingMemory, TestClient]:
            return stack.enter_context(arm(case, w, on))

        base = make(case.width)
        rule = make(case.width, True)
        measured = audit(rule, case)
        width = case.width + measured["rows"] - audit(base, case)["rows"]
        wide = make(width)
        grid = {str(w): make(w)[1] for w in (2, 4, 8, 16, 32) if w > case.width}
        grid["rule"] = rule[1]
        timing(grid, case, 2)
        pilot = {k: statistics.median(v) for k, v in timing(grid, case, 9).items()}
        chosen = min((k for k in pilot if k != "rule"), key=lambda k: abs(pilot[k] - pilot["rule"]))
        latency = make(int(chosen))
        pairs = {"off": base, "rows": wide, "time": latency, "rule": rule}
        records = {k: audit(p, case) for k, p in pairs.items()}
        records["no_read"] = audit(make(case.width, True), case, disable=True)
        records["rows_same_filter"] = audit(make(width, True), case, disable=True)
        records["time_same_filter"] = audit(make(int(chosen), True), case, disable=True)
        clients = {k: p[1] for k, p in pairs.items()}
        timing(clients, case, 3)
        samples = timing(clients, case, n)
        for key, values in samples.items():
            records[key]["ms"] = values
        for record in records.values():
            expected = EXPECTED.get(case.name, POINTER)
            record["pass"] = record["body"] == ([expected] if expected else [])
        assert records["rows"]["rows"] == records["rule"]["rows"], case.name
        assert records["rows_same_filter"]["rows"] == records["rule"]["rows"], case.name
        outcome = {
            k: ("W" if records["rule"]["pass"] else "L")
            if r["pass"] != records["rule"]["pass"]
            else "T"
            for k, r in records.items()
        }
        diag = records["rule"]["diag"]
        visible = bool(diag["visible_added_ids"])
        attributable = visible and records["rule"]["pass"] and not records["no_read"]["pass"]
        return {
            "case": case.name,
            "pilot_ms": pilot,
            "arms": records,
            "vs": outcome,
            "visible_rescue": attributable,
        }


def summarize(results: list[dict[str, Any]]) -> dict[str, Any]:
    """按题计胜负，重复只用于估计延迟。"""
    summary = {}
    for name in results[0]["arms"]:
        arms = [r["arms"][name] for r in results]
        ms = sorted(v for a in arms for v in a.get("ms", []))
        summary[name] = {
            "pass": sum(a["pass"] for a in arms),
            "old": sum("500元" in "".join(a["body"]) for a in arms),
            "rows": sum(a["rows"] for a in arms),
            "sql": sum(a["search_sql"] for a in arms),
            "W": sum(r["vs"][name] == "W" for r in results),
            "L": sum(r["vs"][name] == "L" for r in results),
            "p50": statistics.median(ms) if ms else None,
            "p95": ms[math.ceil(0.95 * len(ms)) - 1] if ms else None,
        }
    return summary


def default_width() -> dict[str, Any]:
    """只把候选宽度换回当前默认值，验证窄池结论是否保持。"""
    width = SearchPolicy().candidate_limit
    results = {}
    for case in CASES:
        arms = {}
        for name, on in (("off", False), ("rule", True)):
            with arm(case, width, on) as pair:
                rec = audit(pair, case)
                expected = EXPECTED.get(case.name, POINTER)
                rec["pass"] = rec["body"] == ([expected] if expected else [])
                arms[name] = rec
        results[case.name] = arms
    return {"width": width, "results": results}


if __name__ == "__main__":
    if "--default-width" in sys.argv:
        report = default_width()
    else:
        rows = [run(case, 31) for case in CASES]
        report = {"summary": summarize(rows), "results": rows}
    sys.stdout.write(json.dumps(report, ensure_ascii=False, indent=2))
