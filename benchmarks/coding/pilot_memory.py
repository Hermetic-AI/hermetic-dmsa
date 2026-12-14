"""机制预试验的记忆侧（goal 提示词 P1-A / P0-C 验收）: 带真实回执的历史回合 → 记忆库.

每道题一个独立的 ``user`` scope（同仓不同题不共享记忆）, 仓库名照常进 scope ——
注意带 ``repo`` 写入时 ``user_id`` 列存的是 scope 键（``user#repo``）, 按原始用户名
过滤会一行都查不到。写入后量三样东西, 都是 P0-C 验收点名的:

- 表行数: 经验卡、``episode_versions``、``evidence_fields``（必须大于 0, 否则这次
  构造不算成功）;
- 七个开关的可触发数（:mod:`benchmarks.coding.switch_eligibility` 的逐案谓词）;
- 逐题历史回合的回执形态计数（有多少回合真的带上了相反对）。

本模块不调模型、不跑测试, 只写库和读库。
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from benchmarks.coding.history_receipts import FAIL_THEN_PASS
from benchmarks.coding.pilot_arms import PilotError
from benchmarks.coding.switch_eligibility import ELIGIBILITY
from dmsa.memory import CodingMemory, SourceMessage
from dmsa.memory.coding.ids import scope_key

COUNTS: dict[str, str] = {
    "episode_cards": "SELECT COUNT(*) FROM chunks WHERE user_id=? AND role='episode'",
    "episode_versions": "SELECT COUNT(*) FROM episode_versions WHERE user_id=?",
    "evidence_fields": "SELECT COUNT(*) FROM evidence_fields WHERE user_id=?",
    "evidence_fields_validation": (
        "SELECT COUNT(*) FROM evidence_fields WHERE user_id=? AND field='validation'"
    ),
    "evidence_fields_failure": (
        "SELECT COUNT(*) FROM evidence_fields WHERE user_id=? AND field='failure'"
    ),
    "observation_status": "SELECT COUNT(*) FROM observation_status WHERE user_id=?",
    "code_anchors": "SELECT COUNT(*) FROM code_anchors WHERE user_id=?",
    "code_relations": "SELECT COUNT(*) FROM code_relations WHERE user_id=?",
    "lineage_superseded": (
        "SELECT COUNT(*) FROM memory_lineage WHERE user_id=? AND relation='SUPERSEDED_BY'"
    ),
}


def user_id(index: int) -> str:
    """第 index 道题的 scope 用户名（不含仓库）。"""
    return f"pilot-{index}"


def scope(index: int, repo: str) -> str:
    """第 index 道题在该仓下的 scope 键。"""
    return scope_key(user_id(index), repo)


def build(items: list[dict[str, Any]], db_path: Path) -> CodingMemory:
    """把逐题历史回合写进一个新的 CodingMemory（调用方负责 close）。"""
    if db_path.exists():
        raise PilotError(f"refuse to reuse an existing memory db: {db_path}")
    db_path.parent.mkdir(parents=True, exist_ok=True)
    memory = CodingMemory(db_path)
    for index, item in enumerate(items):
        repo = str(item["case"]["repo"])
        for turn in item["history"]:
            memory.add(
                str(turn["request_id"]),
                user_id(index),
                str(turn["session_id"]),
                [
                    SourceMessage(str(message["role"]), str(message["content"]))
                    for message in turn["messages"]
                ],
                repo=repo,
            )
    return memory


def table_counts(memory: CodingMemory, user_scope: str) -> dict[str, int]:
    """一个 scope 下与机制触发相关的表行数。"""
    db = memory.store.db
    return {name: int(db.execute(sql, (user_scope,)).fetchone()[0]) for name, sql in COUNTS.items()}


def eligibility(memory: CodingMemory, items: list[dict[str, Any]]) -> dict[str, dict[str, int]]:
    """七个开关的可触发数: 逐题跑谓词, 汇总 n_cases / n_eligible（先验, 不是触发数）。"""
    cases = [
        SimpleNamespace(
            user_id=f"{user_id(index)}#{item['case']['repo']}", query=str(item["case"]["query"])
        )
        for index, item in enumerate(items)
    ]
    switches: dict[str, dict[str, int]] = {}
    for name, predicate in ELIGIBILITY.items():
        eligible = sum(1 for case in cases if predicate(memory, case))
        switches[name] = {"contrast": {"n_cases": len(cases), "n_eligible": eligible}}
    return switches


def publish(items: list[dict[str, Any]], db_path: Path) -> tuple[dict[str, Any], CodingMemory]:
    """写库并返回 (验收报告, 已打开的记忆库); 报告逐题列出表行数与回执形态。"""
    memory = build(items, db_path)
    per_task = []
    for index, item in enumerate(items):
        counts = table_counts(memory, scope(index, str(item["case"]["repo"])))
        statuses = [str(turn.get("receipt_status")) for turn in item["history"]]
        per_task.append(
            {
                "repo": str(item["case"]["repo"]),
                "task": str(item["case"]["task"])[:12],
                "turns": len(statuses),
                "turns_with_receipt": statuses.count(FAIL_THEN_PASS),
                "has_episode_card": counts["episode_cards"] > 0,
                **counts,
            }
        )
    totals = {name: sum(int(row[name]) for row in per_task) for name in COUNTS}
    report = {
        "official_score": None,
        "db": str(db_path),
        "n_tasks": len(per_task),
        "n_tasks_with_card": sum(1 for row in per_task if row["has_episode_card"]),
        "totals": totals,
        "construction_ok": bool(totals["episode_versions"] and totals["evidence_fields"]),
        "switch_eligibility": {
            "switches": eligibility(memory, items),
            "note": "n_eligible 是真实可触发数; 为 0 的开关在该语料上没有对照可言",
        },
        "per_task": per_task,
    }
    return report, memory


def dump(report: dict[str, Any], path: Path) -> None:
    """把验收报告原子落盘。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    tmp.replace(path)
