"""M5 02 离线检查。只读结果，重新计算计费、归因、胜负及热态统计。"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import statistics
import sys
from dataclasses import asdict, replace
from pathlib import Path

from probe import GOLD, POLICY, SCENARIOS, Record, messages, require, score
from run import DIR, GRID, source_hash

from tests.test_recheck_02_replay import CASES, Case


def verify_one(r: Record, case: Case, mode: str, width: int) -> None:
    """重新核对来源、开关、条数、预算及新增交集。"""
    policy = replace(
        POLICY, recheck=int(mode != "core"), candidate_limit=width, max_chars=case.chars
    )
    require(r["policy"] == asdict(policy) and r["mode"] == mode and r["width"] == width, "policy")
    for k, v in score(case, r["hits"]).items():
        require(r[k] == v, "score " + case.name)
    first = set(r["first_ids"])
    require(len(first) == r["first"] and r["rows"] == len(first) + r["extra_rows"], "first")
    diag = r["diag"]
    added = set(diag.get("added_ids", []))
    visible = {hit["id"] for hit in r["hits"]} & added
    require(not added & first and len(added) == r["added"] <= r["extra_rows"], "added")
    require(
        visible == set(diag.get("visible_added_ids", [])) and len(visible) == r["delivered"],
        "delivered",
    )
    if diag:
        out = diag["outcome"]
        require(
            r["attempt"] == int(out["attempted"])
            and r["batch_sql"] == out["sql_count"] <= 1
            and r["extra_rows"] == out["returned_rows"] <= 8
            and out["target_count"] <= 2
            and r["empty"] == int(r["attempt"] and not r["extra_rows"] and not out["error"]),
            "meter",
        )
    if mode not in ("rule", "late"):
        require(r["batch_sql"] == r["attempt"] == r["extra_rows"] == 0, "unexpected lookup")


def verify_group(row: Record, case: Case, kind: str, n: int) -> None:
    """核对每题同预算、配对结果、预试与正式计时的边界。"""
    pilot = row["pilot"]
    meds = {k: statistics.median(v) for k, v in pilot["samples"].items()}
    require(
        meds == pilot["medians"] and all(len(v) == 9 for v in pilot["samples"].values()), "pilot"
    )
    width = min((w for w in GRID if w > case.width), key=lambda w: abs(meds[str(w)] - meds["rule"]))
    arms = row["arms"]
    main = arms["rule"]
    require(width == pilot["choice"] and main["rows"] == arms["rows"]["rows"], "match")
    for k, w in (
        ("rule", case.width),
        ("base", case.width),
        ("rows", case.width + main["extra_rows"]),
        ("time", width),
    ):
        r = arms[k]
        mode = "rule" if k == "rule" else ("core" if kind == "http" else "zero")
        verify_one(r, case, mode, w)
        require(len(r["ms"]) == n and min(r["ms"]) > 0, "samples")
        require(
            r["vs"] == ("T" if r["pass"] == main["pass"] else "W" if main["pass"] else "L"),
            "win/loss",
        )


def verify_totals(rows: list[Record], summaries: Record) -> None:
    """用逐题记录重新求和，不把预热和校准轮算入。"""
    for kind, part in summaries.items():
        require(part["questions"] == len(rows), "denominator")
        for name, summary in part["arms"].items():
            data = [row[kind]["arms"][name] for row in rows]
            for key in (
                "pass",
                "rows",
                "attempt",
                "batch_sql",
                "empty",
                "extra_rows",
                "added",
                "delivered",
                "search_sql",
                "unsafe",
                "old",
                "chars",
                "tokens",
            ):
                require(sum(r[key] for r in data) == summary[key], key)
            for label in "WLT":
                names = [
                    row["case"]["name"]
                    for row, r in zip(rows, data, strict=True)
                    if r["vs"] == label
                ]
                require(names == summary[label], "paired")
            samples = sorted(t for r in data for t in r["ms"])
            require(
                len(samples) == summary["n"]
                and statistics.median(samples) == summary["p50"]
                and samples[math.ceil(0.95 * len(samples)) - 1] == summary["p95"],
                "time",
            )


def verify(data: Record) -> Record:
    """检查完整分母、实际运行的脚本摘要和安全探针。"""
    require(data["product_sha256"] == source_hash() and data["official_score"] is None, "version")
    for path in (
        DIR / "run.py",
        DIR / "probe.py",
        Path("tests/test_recheck_02_replay.py"),
        Path("tests/support_state_support.py"),
    ):
        require(
            hashlib.sha256(path.read_bytes()).hexdigest() == data["sources"][path.name], "source"
        )
    rows = data["results"]
    require(len(rows) == len(SCENARIOS), "missing question")
    seen = []
    for row, case in zip(rows, SCENARIOS, strict=True):
        require(row["case"] == asdict(case) and row["gold"] == GOLD[case.name], "input")
        require(row["messages"] == [list(m) for m in messages(case)], "messages")
        for kind in ("http", "injected"):
            verify_group(row[kind], case, kind, data["rounds"])
            seen.extend(row[kind]["arms"].values())
        for mode in ("core", "rule", "zero"):
            rec = row["width240"][mode]
            verify_one(rec, case, mode, 240)
            seen.append(rec)
    for name, part in (("M4", rows[: len(CASES)]), ("public", rows[len(CASES) :]), ("total", rows)):
        verify_totals(part, data["summary"][name])
    expected = [(case, mode) for case in (CASES[0], SCENARIOS[-1]) for mode in ("expired", "late")]
    require(len(data["faults"]) == len(expected), "missing injection")
    for fault, (case, mode) in zip(data["faults"], expected, strict=True):
        rec = fault["record"]
        require(fault["case"] == case.name, "fault order")
        verify_one(rec, case, mode, case.width)
        seen.append(rec)
        require(
            fault["safe"]
            and not rec["added"]
            and rec["body"] == [case.first]
            and (
                rec["error"] == "TimeoutError" and rec["extra_rows"] > 0
                if mode == "late"
                else rec["diag"]["outcome"]["reason"] == "budget_exhausted"
            ),
            "timeout safety",
        )
    return {
        "questions": len(rows),
        "records": len(seen),
        "faults": len(expected),
        "source_mismatch": sum(not r["source_ok"] for r in seen),
        "budget_fail": sum(not r["budget_ok"] for r in seen),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("results", type=Path, nargs="?", default=DIR / "results.json")
    stats = verify(json.loads(parser.parse_args().results.read_bytes()))
    sys.stdout.write(json.dumps(stats) + "\n")
