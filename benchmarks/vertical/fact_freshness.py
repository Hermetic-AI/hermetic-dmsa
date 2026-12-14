"""F2 事实更新与失效传播的确定性测量: 指定日期 as-of 准确率与失效事实误返率。

为什么需要它: ``docs/note/dev-status-eval-and-next-steps-1208.md`` 第 25 项与 P2 表要求
「事实更新与失效传播」有两个可复现指标——指定日期 as-of 准确率、失效事实误返率。本脚本
用带真值的确定性夹具回放事实层（写入走 ``CodingMemory.add`` 全路径, 查询走
:class:`dmsa.memory.kernel.views.EvidenceViews` 的事实通道）, 不调用任何模型。

「失效」在此指任何不应在该查询口径下出现的值: 被同键撤销/被取代的旧值、时间窗已过期的
区间值、以及查询日尚未生效的未来计划值。指标是本地代理指标, ``official_score`` 恒为
null; 夹具是作者构造的最小语义对照, 不是外部数据集成绩。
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
from dmsa.memory.kernel.views import EvidenceViews
from dmsa.observability.logging import get_logger

LOG = get_logger(__name__)

CAVEATS = (
    "夹具是作者构造的最小语义对照（每场景 1-2 条写入）, 不是外部数据集。",
    "只覆盖事实层 temporal_facts 的同键撤销/有界时间窗/别名/两跳, 不覆盖观测层与图通道。",
    "回放不调用任何模型, 不含生成方差; official_score 恒为 null, 仅本地代理指标。",
)


@dataclass(frozen=True)
class Query:
    """一次带真值的查询: 期望值、不应出现的失效值、查询日期与写入序号。"""

    question: str
    valid_at: str
    write_index: int  # 第几次写入之后的 revision; -1 表示全部写完
    expect: str
    forbidden: tuple[str, ...] = ()


@dataclass(frozen=True)
class Case:
    """一个事实演化场景及其查询真值。"""

    name: str
    writes: tuple[str, ...]
    queries: tuple[Query, ...] = field(default_factory=tuple)


CASES: tuple[Case, ...] = (
    Case(
        "undated_move_revokes_older",
        ("Mia lives in Paris", "Mia lives in Rome"),
        (
            Query("where does mia live", "2026-06-01", 0, "paris", ("rome",)),
            Query("where does mia live", "2026-06-01", -1, "rome", ("paris",)),
        ),
    ),
    Case(
        "dated_plan_serializes",
        ("Noah lives in Madrid", "Noah lives in Berlin from 2030-01-01"),
        (
            Query("where does noah live", "2029-06-01", -1, "madrid", ("berlin",)),
            Query("where does noah live", "2030-06-01", -1, "berlin", ("madrid",)),
        ),
    ),
    Case(
        "temporary_window_overlay",
        ("Ivy lives in Seoul", "as of 2026-01-01, Ivy lives in Tokyo until 2026-06-01"),
        (
            Query("where does ivy live", "2026-03-01", -1, "tokyo"),
            Query("where does ivy live", "2026-08-01", -1, "seoul", ("tokyo",)),
        ),
    ),
    Case(
        "explicit_correction_supersedes",
        ("Liam reports to Omar", "Liam reports to Pam"),
        (
            Query("who does liam report to", "2026-06-01", -1, "pam", ("omar",)),
            Query("who does liam report to", "2026-06-01", 0, "omar", ("pam",)),
        ),
    ),
    Case(
        "alias_resolves_subject",
        ("Quin is also known as Quinn", "Quin lives in Oslo"),
        (Query("where does quinn live", "2026-06-01", -1, "oslo"),),
    ),
    Case(
        "manager_home_two_hop",
        ("Sam reports to Tess", "Tess lives in Lima"),
        (Query("where does the manager of sam live", "2026-06-01", -1, "lima"),),
    ),
)


def run_case(case: Case) -> list[dict[str, Any]]:
    """在一个独立库上回放场景并逐查询打分。"""
    with tempfile.TemporaryDirectory() as tmp:
        mem = CodingMemory(Path(tmp) / "db")
        revisions: list[int] = []
        try:
            for i, text in enumerate(case.writes):
                revisions.append(
                    mem.add(f"{case.name}-{i}", "bench", "s", [SourceMessage("user", text)])
                )
            views = EvidenceViews(mem.store)
            rows = []
            for query in case.queries:
                revision = revisions[query.write_index]
                hits = views.resolve(query.question, "bench", "", 8, (), query.valid_at, revision)
                joined = "\n".join(h.content for h in (hits or []))
                lower = joined.casefold()
                rows.append(
                    {
                        "case": case.name,
                        "query": query.question,
                        "valid_at": query.valid_at,
                        "revision": revision,
                        "expect": query.expect,
                        "forbidden": list(query.forbidden),
                        "returned": joined[:400],
                        "correct": query.expect.casefold() in lower,
                        "stale_misreturn": [v for v in query.forbidden if v.casefold() in lower],
                    }
                )
            return rows
        finally:
            mem.close()


def build(cases: tuple[Case, ...] = CASES) -> dict[str, Any]:
    """回放全部场景并汇总 as-of 准确率与失效事实误返率。"""
    if not cases:
        raise DMSAError("no fact freshness cases given")
    rows = [row for case in cases for row in run_case(case)]
    expected = [row for row in rows if row["expect"]]
    guarded = [row for row in rows if row["forbidden"]]
    correct = sum(1 for row in expected if row["correct"])
    misreturns = sum(1 for row in guarded if row["stale_misreturn"])
    return {
        "official_score": None,
        "metric_type": "本地代理指标（official_score: null，非官方评测成绩）",
        "purpose": "F2 事实更新与失效传播：指定日期 as-of 准确率与失效事实误返率",
        "scope": "确定性夹具回放，不调用模型；只覆盖事实层 temporal_facts 语义",
        "basis": {
            "write_path": "CodingMemory.add → index_fact（含同键撤销 reconcile_on_insert）",
            "query_path": "EvidenceViews.resolve 的事实通道（fact_hits）",
            "metrics": {
                "as_of_accuracy": "期望值出现在返回证据中的查询占比",
                "stale_fact_misreturn_rate": "带失效禁值的查询中出现任一禁值的占比",
            },
            "stale_definition": (
                "不应在该查询口径下出现的值：被撤销/被取代的旧值、时间窗已过的区间值、"
                "查询日尚未生效的未来计划值"
            ),
        },
        "cases": [{"name": case.name, "writes": list(case.writes)} for case in cases],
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
    """命令行入口：回放夹具并写出事实新鲜度报表。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    payload = build()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
    )
    LOG.info(
        "fact freshness written",
        output=str(args.output),
        queries=payload["results"]["queries"],
        as_of_accuracy=payload["results"]["as_of_accuracy"],
        stale_misreturn=payload["results"]["stale_fact_misreturn_rate"],
    )


if __name__ == "__main__":
    main()
