"""同切片横向汇总与按题分页比较。"""

from __future__ import annotations

import json
import math
import sqlite3
from collections import defaultdict
from statistics import fmean

from dmsa.console.comparison.profiles import diagnostic
from dmsa.console.comparison.store import Json, one
from dmsa.errors import ConsoleError


def aggregate(rows: list[sqlite3.Row]) -> Json:
    """采用最近秩百分位，缺失的指标不填零。"""
    valid = [r for r in rows if r["status"] == "success"]
    latency = sorted(r["latency"] for r in valid if r["latency"] is not None)
    tokens = [r["tokens"] for r in valid if r["tokens"] is not None]

    def mean(key: str) -> float | None:
        values = [r[key] for r in valid if r[key] is not None]
        return fmean(values) if values else None

    return {
        "total": len(rows),
        "completed": len(valid),
        "failed": sum(r["status"] == "failed" for r in rows),
        "f1": mean("f1"),
        "judge": mean("judge"),
        "judge_all": sum(r["judge"] or 0 for r in valid) / len(rows)
        if mean("judge") is not None
        else None,
        "unsupported": sum(bool(r["unsupported"]) for r in valid),
        "dimensions": {k: mean(k) for k in ("recall", "current", "answer", "avoid_stale")},
        "denominators": {
            k: sum(r[k] is not None for r in valid)
            for k in ("recall", "current", "answer", "avoid_stale")
        },
        "p50_ms": latency[math.ceil(0.50 * len(latency)) - 1] if latency else None,
        "p95_ms": latency[math.ceil(0.95 * len(latency)) - 1] if latency else None,
        "tokens": sum(tokens) if tokens and len(tokens) == len(valid) else None,
    }


def compare(db: sqlite3.Connection, exp: str, group_by: str, category: str) -> Json:
    """每个系统只装载数值列，避免读取大段记忆。"""
    if group_by not in ("", "category"):
        raise ConsoleError("invalid group_by")
    sid = one(db, "SELECT split_id FROM experiments WHERE id=?", exp)[0]
    items = []
    for run, system, snapshot in db.execute(
        "SELECT id,system_id,snapshot FROM runs WHERE experiment_id=? ORDER BY rowid", (exp,)
    ):
        groups: dict[str | None, list[sqlite3.Row]] = defaultdict(list)
        for r in db.execute(
            """SELECT s.category,r.status,r.f1,r.judge,r.latency,r.tokens,
                 json_extract(r.detail,'$.unsupported') AS unsupported,
                 json_extract(r.detail,'$.dimensions.recall') AS recall,
                 json_extract(r.detail,'$.dimensions.current') AS current,
                 json_extract(r.detail,'$.dimensions.answer') AS answer,
                 json_extract(r.detail,'$.dimensions.avoid_stale') AS avoid_stale
                 FROM samples s JOIN results r ON s.case_id=r.case_id
                 WHERE s.split_id=? AND r.run_id=? AND (?='' OR s.category=?)""",
            (sid, run, category, category),
        ):
            groups[r[0] if group_by else category or None].append(r)
        for key, rows in groups.items():
            items.append(
                dict(
                    system_id=system,
                    name=json.loads(snapshot)["name"],
                    diagnostic=diagnostic(json.loads(snapshot)),
                    evaluation=json.loads(snapshot).get("evaluation"),
                    category=key,
                    **aggregate(rows),
                )
            )
    return {"items": items, "experiment_id": exp}


def cases(
    db: sqlite3.Connection, exp: str, diff_only: bool, category: str, limit: int, offset: int
) -> Json:
    """先按题号筛选分歧再分页，失败和未评分不当作零。"""
    if not 1 <= limit <= 200 or offset < 0:
        raise ConsoleError("invalid pagination")
    sid = one(db, "SELECT split_id FROM experiments WHERE id=?", exp)[0]
    where = """ FROM samples s WHERE s.split_id=? AND (?='' OR s.category=?)"""
    args: tuple[str, ...] = (sid, category, category)
    if diff_only:
        where += """ AND EXISTS(SELECT 1 FROM results r JOIN runs u ON r.run_id=u.id
             WHERE u.experiment_id=? AND r.case_id=s.case_id AND r.status='success'
             GROUP BY r.case_id HAVING min(r.f1)<>max(r.f1) OR min(r.judge)<>max(r.judge))"""
        args = (*args, exp)
    total = db.execute("SELECT count(*)" + where, args).fetchone()[0]
    items = []
    for row in db.execute(
        "SELECT body" + where + " ORDER BY position LIMIT ? OFFSET ?", (*args, limit, offset)
    ):
        sample = json.loads(row[0])
        sample.pop("sessions")
        results = []
        for r in db.execute(
            """SELECT u.system_id,r.status,r.attempt,r.detail FROM runs u
                 JOIN results r ON u.id=r.run_id WHERE u.experiment_id=? AND r.case_id=?
                 ORDER BY u.rowid""",
            (exp, sample["case_id"]),
        ):
            detail = json.loads(r[3] or "{}")
            detail.update(system_id=r[0], status=r[1], attempt=r[2])
            results.append(detail)
        items.append(dict(sample, results=results))
    return {"items": items, "total": total, "limit": limit, "offset": offset}
