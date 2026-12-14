"""RSI 控制台测试共用的轨迹、标签与策略版本夹具。"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from dmsa.gradient.feedback import RetrievalFeedbackStore
from dmsa.gradient.integrated import IntegratedRSI
from dmsa.memory import CodingMemory
from tests.console_support import build_store

SCOPE = "repo-a"


def seed_rsi(path: Path) -> dict[str, Any]:
    """建库并写入两条带显式标签与任务结果的轨迹，外加一条未标注轨迹。"""
    build_store(path)
    memory = CodingMemory(path)
    traces: list[str] = []
    try:
        rsi = IntegratedRSI(memory)
        relevant = memory.search("cache", SCOPE, 5)[0].id
        store = RetrievalFeedbackStore(path)
        try:
            for index in range(2):
                trace_id = rsi.search("cache", SCOPE, 5, task_id=f"task-{index}")["trace_id"]
                rsi.record_task_result(SCOPE, f"task-{index}", trace_id, "failure")
                store.feedback(SCOPE, trace_id, "failure", "missing_context", [relevant])
                traces.append(trace_id)
            traces.append(rsi.search("cache", SCOPE, 5, task_id="task-open")["trace_id"])
            store.event(SCOPE, "seed", {"seeded": True})
        finally:
            store.close()
    finally:
        memory.close()
    return {"relevant": relevant, "traces": traces}


def read_events(path: Path) -> list[dict[str, Any]]:
    """直接读取审计事件表。"""
    db = sqlite3.connect(str(path))
    db.row_factory = sqlite3.Row
    try:
        return [dict(row) for row in db.execute("SELECT kind, payload FROM rsi_events ORDER BY id")]
    finally:
        db.close()


def active_rows(path: Path) -> list[tuple[Any, ...]]:
    """读取 rsi_active 的全部行。"""
    db = sqlite3.connect(str(path))
    try:
        return list(db.execute("SELECT scope, version FROM rsi_active ORDER BY scope"))
    finally:
        db.close()


def store_version(path: Path, scope: str, version: str, policy: dict[str, Any]) -> None:
    """插入一个已存储的策略版本，供回滚测试使用。"""
    db = sqlite3.connect(str(path))
    try:
        with db:
            db.execute(
                "INSERT OR IGNORE INTO rsi_versions VALUES(?,?,?)",
                (scope, version, json.dumps(policy)),
            )
    finally:
        db.close()


def activate_version(path: Path, scope: str, version: str, policy: dict[str, Any]) -> None:
    """写入一个已存储并已激活的策略版本。"""
    store_version(path, scope, version, policy)
    db = sqlite3.connect(str(path))
    try:
        with db:
            db.execute("INSERT OR REPLACE INTO rsi_active VALUES(?,?)", (scope, version))
    finally:
        db.close()
