"""F2 支持边失效传播的确定性测量: stale 剔除率与恢复通道正确性。

为什么需要它: ``docs/note/innovation-and-backlog-summary-1205.md`` F2 要求
「撤销强依赖唯一支持边后派生事实转 stale, 有独立支持则重算, 弱依赖转 uncertain」。
本脚本用带真值的确定性夹具回放该生命周期（写入走 ``CodingMemory.add`` 全路径,
支持边在前提被撤销**之前**显式登记, 查询走
:class:`dmsa.memory.kernel.views.EvidenceViews` 的事实通道）, 不调用任何模型。

指标是本地代理指标, ``official_score`` 恒为 null; 夹具是作者构造的最小语义对照,
不是外部数据集成绩。既有 ``fact-freshness-1208.json`` 结果不受本脚本影响。
"""

from __future__ import annotations

import argparse
import json
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from dmsa.errors import DMSAError
from dmsa.memory import CodingMemory, SourceMessage
from dmsa.memory.adapters.fact_supersede import repromote
from dmsa.memory.adapters.fact_support import (
    STRENGTH_STRONG,
    STRENGTH_WEAK,
    record_support,
)
from dmsa.memory.kernel.views import EvidenceViews
from dmsa.observability.logging import get_logger

LOG = get_logger(__name__)

CAVEATS = (
    "夹具是作者构造的最小语义对照（每场景 2-3 条写入）, 不是外部数据集。",
    "支持边由夹具显式登记; 系统不自动推断派生关系。",
    "回放不调用任何模型, 不含生成方差; official_score 恒为 null, 仅本地代理指标。",
)


@dataclass(frozen=True)
class Edge:
    """一条支持边: 派生事实与前提各自的 (subject, relation) 及依赖强度。"""

    derived: tuple[str, str]
    premise: tuple[str, str]
    strength: str = STRENGTH_STRONG


@dataclass(frozen=True)
class Query:
    """一次带真值的查询: 期望值、不应出现的失效值与查询日期。"""

    question: str
    valid_at: str
    expect: str
    forbidden: tuple[str, ...] = ()
    phase: str = "final"


@dataclass(frozen=True)
class Case:
    """一个支持边生命周期场景: 前提种子写入、支持边、触发撤销写入与查询真值。"""

    name: str
    seed_writes: tuple[str, ...]
    edges: tuple[Edge, ...]
    trigger_writes: tuple[str, ...] = ()
    repromote_premise: tuple[str, str] | None = None
    queries: tuple[Query, ...] = field(default_factory=tuple)


CASES: tuple[Case, ...] = (
    Case(
        "unique_strong_support_stale",
        ("Alice lives in Paris", "Carol lives in Paris"),
        (Edge(("carol", "home"), ("alice", "home"), STRENGTH_STRONG),),
        ("Alice lives in Berlin",),
        queries=(
            Query("where does carol live", "2026-06-01", "paris", phase="seeded"),
            Query("where does carol live", "2026-06-01", "", ("paris",)),
        ),
    ),
    Case(
        "independent_support_recomputed",
        ("Alice lives in Paris", "Bob reports to Alice", "Carol lives in Paris"),
        (
            Edge(("carol", "home"), ("alice", "home"), STRENGTH_STRONG),
            Edge(("carol", "home"), ("bob", "manager"), STRENGTH_STRONG),
        ),
        ("Alice lives in Berlin",),
        queries=(Query("where does carol live", "2026-06-01", "paris"),),
    ),
    Case(
        "weak_only_support_uncertain_kept",
        ("Dana lives in Cairo", "Erin lives in Cairo"),
        (Edge(("erin", "home"), ("dana", "home"), STRENGTH_WEAK),),
        ("Dana lives in Oslo",),
        queries=(Query("where does erin live", "2026-06-01", "cairo"),),
    ),
    Case(
        "repromote_restores_derived",
        ("Alice lives in Paris", "Carol lives in Paris"),
        (Edge(("carol", "home"), ("alice", "home"), STRENGTH_STRONG),),
        ("Alice lives in Berlin",),
        repromote_premise=("alice", "home"),
        queries=(Query("where does carol live", "2026-06-01", "paris"),),
    ),
)


def _fact_ids(mem: CodingMemory, subject: str, relation: str) -> list[tuple[str, str]]:
    """按 (subject, relation) 取事实行的 (mid, body) 键."""
    rows = mem.store.db.execute(
        "SELECT mid, body FROM temporal_facts WHERE user_id=? AND subject=? AND relation=?",
        ("bench", subject, relation),
    ).fetchall()
    return [(str(row["mid"]), str(row["body"])) for row in rows]


def run_case(case: Case) -> list[dict[str, Any]]:
    """在一个独立库上回放场景并逐查询打分。"""
    with tempfile.TemporaryDirectory() as tmp:
        mem = CodingMemory(Path(tmp) / "db")
        try:
            seed_revisions = [
                mem.add(f"{case.name}-s{i}", "bench", "s", [SourceMessage("user", text)])
                for i, text in enumerate(case.seed_writes)
            ]
            for edge in case.edges:
                derived = _fact_ids(mem, *edge.derived)[0]
                premise = _fact_ids(mem, *edge.premise)[0]
                record_support(
                    mem.store.db,
                    "bench",
                    derived[0],
                    derived[1],
                    [premise],
                    edge.strength,
                )
            for i, text in enumerate(case.trigger_writes):
                mem.add(f"{case.name}-t{i}", "bench", "s", [SourceMessage("user", text)])
            if case.repromote_premise is not None:
                premise = _fact_ids(mem, *case.repromote_premise)[0]
                repromote(
                    mem.store.db,
                    "bench",
                    premise[0],
                    premise[1],
                    decided_by="bench",
                    revision=max(seed_revisions) + 1,
                )
            views = EvidenceViews(mem.store)
            rows = []
            for query in case.queries:
                revision = max(seed_revisions) if query.phase == "seeded" else None
                hits = views.resolve(query.question, "bench", "", 8, (), query.valid_at, revision)
                joined = "\n".join(hit.content for hit in (hits or []))
                lower = joined.casefold()
                rows.append(
                    {
                        "case": case.name,
                        "query": query.question,
                        "phase": query.phase,
                        "expect": query.expect,
                        "forbidden": list(query.forbidden),
                        "returned": joined[:400],
                        "correct": bool(query.expect) and query.expect.casefold() in lower,
                        "stale_misreturn": [v for v in query.forbidden if v.casefold() in lower],
                    }
                )
            return rows
        finally:
            mem.close()


def build(cases: tuple[Case, ...] = CASES) -> dict[str, Any]:
    """回放全部场景并汇总 as-of 准确率与失效事实误返率。"""
    if not cases:
        raise DMSAError("no fact support cases given")
    rows = [row for case in cases for row in run_case(case)]
    expected = [row for row in rows if row["expect"]]
    guarded = [row for row in rows if row["forbidden"]]
    correct = sum(1 for row in expected if row["correct"])
    misreturns = sum(1 for row in guarded if row["stale_misreturn"])
    return {
        "official_score": None,
        "metric_type": "本地代理指标（official_score: null，非官方评测成绩）",
        "purpose": "F2 支持边失效传播：stale 剔除、独立支持重算、弱依赖保留与恢复通道",
        "scope": "确定性夹具回放，不调用模型；只覆盖事实层支持边生命周期语义",
        "basis": {
            "write_path": "CodingMemory.add → index_fact → reconcile_on_insert（撤销自动传播）",
            "edge_path": "fact_support.record_support 在触发写入前显式登记支持边",
            "query_path": "EvidenceViews.resolve 的事实通道（fact_hits，active_filter 剔除 stale）",
            "metrics": {
                "as_of_accuracy": "期望值出现在返回证据中的查询占比",
                "stale_fact_misreturn_rate": "带失效禁值的查询中出现任一禁值的占比",
            },
        },
        "cases": [
            {
                "name": case.name,
                "seed_writes": list(case.seed_writes),
                "trigger_writes": list(case.trigger_writes),
            }
            for case in cases
        ],
        "rows": rows,
        "results": {
            "queries": len(rows),
            "as_of_accuracy": correct / len(expected) if expected else None,
            "stale_fact_misreturn_rate": misreturns / len(guarded) if guarded else None,
            "correct_expectations": f"{correct}/{len(expected)}",
            "misreturns": f"{misreturns}/{len(guarded)}",
        },
        "caveats": list(CAVEATS),
    }


def main() -> None:
    """命令行入口：回放夹具并写出支持边生命周期报表。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    payload = build()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
    )
    LOG.info(
        "fact support lifecycle written",
        output=str(args.output),
        queries=payload["results"]["queries"],
        as_of_accuracy=payload["results"]["as_of_accuracy"],
        stale_misreturn=payload["results"]["stale_fact_misreturn_rate"],
    )


if __name__ == "__main__":
    main()
