"""独立运行公开样例状态检查和三档成本诊断。"""

import argparse
import json
import platform
import sqlite3
import sys
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from audit05 import exercise
from cost05 import bench


def run() -> None:
    """按规模轮换三档顺序，保留原始耗时与所有失败。"""
    parser = argparse.ArgumentParser()
    parser.add_argument("--cycles", type=int, default=30)
    parser.add_argument("--hot", type=int, default=5)
    parser.add_argument("--noise", nargs="+", type=int, default=[0, 100, 500])
    parser.add_argument("--mode", choices=("all", "audit", "timing"), default="all")
    parser.add_argument("--output", choices=("results", "rerun"), default="rerun")
    args = parser.parse_args()
    if min(args.hot, args.cycles) < 1 or min(args.noise) < 0:
        parser.error("重复数须为正，背景规模不可为负")
    result: dict[str, Any] = {
        "official_score": None,
        "args": vars(args),
        "python": sys.version,
        "platform": platform.platform(),
        "sqlite": sqlite3.sqlite_version,
        "started": datetime.now().astimezone().isoformat(),
    }
    audit: list[list[dict[str, Any]]] = []
    runs: list[dict[str, Any]] = []
    failures: list[str] = []
    with TemporaryDirectory(prefix="m5-cost05-") as folder:
        root = Path(folder)
        if args.mode != "timing":
            for level in range(3):
                records = exercise(root / f"audit{level}", level)
                audit.append(records)
                failures.extend(f"{level}:{r['step']}" for r in records if not r["ok"])
            for one, two in zip(audit[1], audit[2], strict=True):
                if one["hits"] != two["hits"]:
                    failures.append(f"delivery mismatch {one['step']}")
        if args.mode != "audit":
            for trace in (False, True):
                for pos, noise in enumerate(args.noise):
                    for offset in range(3):
                        level = (offset + pos) % 3
                        row = bench(
                            root / f"test{len(runs)}", level, noise, args.cycles, args.hot, trace
                        )
                        runs.append(row)
                        failures.extend(f"{level}/{noise}/{trace}: {s}" for s in row["failures"])
    result.update(
        audit=audit, runs=runs, failures=failures, finished=datetime.now().astimezone().isoformat()
    )
    output = Path(__file__).with_name(args.output + ".json")
    output.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    if failures:
        sys.exit(1)


if __name__ == "__main__":
    run()
