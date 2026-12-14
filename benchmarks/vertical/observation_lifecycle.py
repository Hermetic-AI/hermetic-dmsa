"""F2 观测层同键撤销的确定性测量: as-of 证据可见率与失效观测误返率。

为什么需要它: ``docs/note/dev-status-eval-and-next-steps-1208.md`` 第 12/25 项的观测层
要求「同键撤销与 re-promote」在查询口径下可验证。本脚本用带真值的确定性夹具回放
该生命周期（写入走 ``CodingMemory.add`` 全路径, 撤销/恢复走
:mod:`dmsa.memory.kernel.observation_lifecycle` 显式通道, 查询走
:func:`dmsa.memory.kernel.observations.condition_notes` 观测通道）, 不调用任何模型。

指标是本地代理指标, ``official_score`` 恒为 null; 夹具是作者构造的最小语义对照,
不是外部数据集成绩。既有 ``fact-freshness-1208.json`` 与
``fact-support-lifecycle-1208.json`` 结果不受本脚本影响。
"""

from __future__ import annotations

import argparse
import json
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from dmsa.errors import DMSAError
from dmsa.memory import AsOf, CodingMemory, SourceMessage
from dmsa.memory.kernel.observation_lifecycle import (
    cond_key,
    observation_history,
    repromote_observation,
    revoke_observation,
)
from dmsa.memory.kernel.observations import condition_notes, parse_observations
from dmsa.observability.logging import get_logger

LOG = get_logger(__name__)

CAVEATS = (
    "夹具是作者构造的最小语义对照（每场景 2-3 条写入）, 不是外部数据集。",
    "只覆盖观测层条件配对通道（condition_notes）, 不覆盖检索排序与证据装包。",
    "回放不调用任何模型, 不含生成方差; official_score 恒为 null, 仅本地代理指标。",
)

PASS_LINE = "metric=price cache=off expected=100 actual=100"
FAIL_LINE = "metric=price cache=on expected=100 actual=120"
FIX_LINE = "metric=price cache=on expected=100 actual=100"

ALL = 2**31


@dataclass(frozen=True)
class Query:
    """一次带真值的查询: 期望引文、不应出现的失效引文与时间线位置。"""

    expect: str = ""
    forbidden: tuple[str, ...] = ()
    phase: str = "final"
    after_requests: int = ALL
    after_actions: int = 0
    as_of_revision: int | None = None


@dataclass(frozen=True)
class Action:
    """一个显式生命周期动作: revoke / repromote 及其目标引文。"""

    kind: str  # "revoke" | "repromote"
    quote: str
    revision: int


@dataclass(frozen=True)
class Case:
    """一个观测生命周期场景: 请求级写入、显式动作与查询真值。"""

    name: str
    writes: tuple[tuple[str, ...], ...]
    actions: tuple[Action, ...] = ()
    queries: tuple[Query, ...] = field(default_factory=tuple)


CASES: tuple[Case, ...] = (
    Case(
        "supersede_hides_stale_verdict",
        ((PASS_LINE, FAIL_LINE), (FIX_LINE,)),
        queries=(
            Query(expect=FAIL_LINE, phase="seeded", after_requests=1),
            Query(forbidden=(FAIL_LINE,)),
        ),
    ),
    Case(
        "same_revision_conflict_keeps_both_no_pair",
        ((FAIL_LINE, FIX_LINE),),
        queries=(Query(forbidden=(FAIL_LINE, FIX_LINE)),),
    ),
    Case(
        "explicit_revoke_then_repromote",
        ((PASS_LINE, FAIL_LINE),),
        (
            Action("revoke", FAIL_LINE, 5),
            Action("repromote", FAIL_LINE, 6),
        ),
        queries=(
            Query(forbidden=(FAIL_LINE,), phase="revoked", after_actions=1),
            Query(expect=FAIL_LINE, phase="repromoted", after_actions=2),
        ),
    ),
    Case(
        "time_travel_ignores_later_revocation",
        ((PASS_LINE, FAIL_LINE),),
        (Action("revoke", FAIL_LINE, 5),),
        queries=(
            Query(expect=FAIL_LINE, phase="seeded", after_actions=1, as_of_revision=2),
            Query(forbidden=(FAIL_LINE,), after_actions=1),
        ),
    ),
)


def _notes(mem: CodingMemory, as_of: AsOf | None) -> str:
    """以全部切片为种子取观测通道的配对笔记, 拼接为可判定文本。"""
    seeds = {row["id"]: 1.0 for row in mem.store.rows("bench")}
    notes = condition_notes(mem.store, "bench", seeds, as_of, 1.0)
    return "\n".join(notes.values())


def _apply_action(mem: CodingMemory, action: Action) -> None:
    """调用显式撤销/恢复通道处理一个动作."""
    observation = parse_observations(action.quote)[0]
    key = cond_key(observation.conditions)
    rows = observation_history(mem.store.db, "bench", "s", observation.metric, key)
    row = next(r for r in rows if r["quote"] == action.quote)
    call = revoke_observation if action.kind == "revoke" else repromote_observation
    call(
        mem.store.db,
        "bench",
        "s",
        str(row["mid"]),
        str(row["quote"]),
        observation.metric,
        key,
        decided_by="bench",
        revision=action.revision,
    )


def run_case(case: Case) -> list[dict[str, Any]]:
    """在一个独立库上沿时间线回放场景并逐查询打分。"""
    with tempfile.TemporaryDirectory() as tmp:
        mem = CodingMemory(Path(tmp) / "db")
        try:
            written = 0
            applied = 0
            rows = []
            for query in case.queries:
                while written < min(query.after_requests, len(case.writes)):
                    mem.add(
                        f"{case.name}-r{written}",
                        "bench",
                        "s",
                        [SourceMessage("tool", text) for text in case.writes[written]],
                    )
                    written += 1
                while applied < min(query.after_actions, len(case.actions)):
                    _apply_action(mem, case.actions[applied])
                    applied += 1
                as_of = AsOf(revision=query.as_of_revision) if query.as_of_revision else None
                joined = _notes(mem, as_of)
                lower = joined.casefold()
                rows.append(
                    {
                        "case": case.name,
                        "phase": query.phase,
                        "as_of_revision": query.as_of_revision,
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
    """回放全部场景并汇总 as-of 证据可见率与失效观测误返率。"""
    if not cases:
        raise DMSAError("no observation lifecycle cases given")
    rows = [row for case in cases for row in run_case(case)]
    expected = [row for row in rows if row["expect"]]
    guarded = [row for row in rows if row["forbidden"]]
    correct = sum(1 for row in expected if row["correct"])
    misreturns = sum(1 for row in guarded if row["stale_misreturn"])
    return {
        "official_score": None,
        "metric_type": "本地代理指标（official_score: null，非官方评测成绩）",
        "purpose": "F2 观测层同键撤销：as-of 证据可见率与失效观测误返率",
        "scope": "确定性夹具回放，不调用模型；只覆盖观测层条件配对通道",
        "basis": {
            "write_path": "CodingMemory.add → index_message → record_observation（同键双向归位）",
            "action_path": "observation_lifecycle.revoke_observation / repromote_observation",
            "query_path": "condition_notes 观测通道（按查询口径过滤已撤销观测）",
            "metrics": {
                "as_of_accuracy": "期望引文出现在配对笔记中的查询占比",
                "stale_observation_misreturn_rate": "带失效禁值的查询中出现任一禁值的占比",
            },
        },
        "cases": [
            {"name": case.name, "writes": [list(w) for w in case.writes]} for case in cases
        ],
        "rows": rows,
        "results": {
            "queries": len(rows),
            "as_of_accuracy": correct / len(expected) if expected else None,
            "stale_observation_misreturn_rate": misreturns / len(guarded) if guarded else None,
            "correct_expectations": f"{correct}/{len(expected)}",
            "misreturns": f"{misreturns}/{len(guarded)}",
        },
        "caveats": list(CAVEATS),
    }


def main() -> None:
    """命令行入口：回放夹具并写出观测生命周期报表。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    payload = build()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
    )
    LOG.info(
        "observation lifecycle written",
        output=str(args.output),
        queries=payload["results"]["queries"],
        as_of_accuracy=payload["results"]["as_of_accuracy"],
        stale_misreturn=payload["results"]["stale_observation_misreturn_rate"],
    )


if __name__ == "__main__":
    main()
