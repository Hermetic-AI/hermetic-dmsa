"""只读回放旧答案。独立写出版本和原因码，保留原裁判与历史记录。"""

from __future__ import annotations

import argparse
import json
import sqlite3
from contextlib import closing
from pathlib import Path

from benchmarks.comparison.grading import grade
from dmsa.console.comparison.profiles import SCORE
from dmsa.console.comparison.store import Json
from dmsa.errors import ConsoleError


def replay(path: Path, experiment: str) -> Json:
    """只输出编号、评分与原因，不写问题、记忆、回答。"""
    items: list[Json] = []
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        rows = db.execute(
            """SELECT s.body, u.snapshot,r.status,r.detail,r.judge
               FROM runs u JOIN experiments e ON e.id=u.experiment_id
               JOIN results r ON r.run_id=u.id
               JOIN samples s ON s.split_id=e.split_id AND s.case_id=r.case_id
               WHERE e.id=? ORDER BY u.rowid,s.position""",
            (experiment,),
        )
        for raw, snap, status, detail, judge in rows:
            case = json.loads(raw)
            data = json.loads(detail or "{}")
            cfg = json.loads(snap)
            item = {
                "system": cfg["connection"].get("arm", cfg["id"]),
                "system_id": cfg["id"],
                "case_id": case["case_id"],
                "status": status,
                "old_judge": judge,
            }
            if status == "success":
                origins = data.get("evidence_positions", data.get("audit", {}).get("origins"))
                if "rubric" in case and origins is None:
                    item["status"] = "missing_provenance"
                else:
                    item["review"] = grade(
                        case, data["prediction"], data["retrieved_memories"], origins
                    )
            items.append(item)
    if not items:
        raise ConsoleError("unknown or empty experiment")
    return {"official_score": None, "score_version": SCORE, "items": items}


def main() -> None:
    """离线使用，输出目标已存在时中止。"""
    parser = argparse.ArgumentParser()
    parser.add_argument("experiment")
    parser.add_argument(
        "--database", type=Path, default=Path("benchmarks/results/.console-jobs/comparison.sqlite")
    )
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = replay(args.database, args.experiment)
    with args.output.open("x", encoding="utf-8") as out:
        json.dump(result, out, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    main()
