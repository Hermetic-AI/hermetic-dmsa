"""M5 02 强对照。所有实验在独立临时库运行，不改产品或外部接口。"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import platform
import statistics
from contextlib import ExitStack
from dataclasses import asdict
from pathlib import Path
from time import perf_counter_ns
from typing import Any

from probe import (
    GOLD,
    SCENARIOS,
    Arm,
    Record,
    audit,
    inject,
    messages,
    require,
    setup,
)

import dmsa
from tests.test_recheck_02_replay import CASES, Case, request

EXPECTED_HASH = "975ced550df7a18c621ccb47b75453df553f4b2ddfe236acefc5ff2f11b5bda4"
GRID = (2, 4, 8, 16, 32)
DIR = Path(__file__).resolve().parent


def source_hash() -> str:
    """核验实际导入的 327 份产品源码，与 M4 最终产品集合对齐。"""
    root = Path(dmsa.__file__).resolve().parents[2]
    files = {
        p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in (root / "src").rglob("*.py")
    }
    payload = "".join(f"{files[p]}  {p}\n" for p in sorted(files))
    result = hashlib.sha256(payload.encode()).hexdigest()
    require(len(files) == 327 and result == EXPECTED_HASH, "M4 final hash mismatch")
    return result


def times(group: dict[str, Arm], case: Case, n: int, reference: Record) -> dict[str, list[float]]:
    """轮换起始臂，计入 HTTP 解码，独立核对每轮 ID、分数、正文一致。"""
    names = list(group)
    samples: dict[str, list[float]] = {name: [] for name in names}
    with inject(list(group.values())):
        for i in range(n + 3):
            start = i % len(names)
            for name in names[start:] + names[:start]:
                t0 = perf_counter_ns()
                hits = request(group[name].http, case)
                dt = (perf_counter_ns() - t0) / 1e6
                if name in reference:
                    require(hits == reference[name]["hits"], f"drift {case.name}/{name}")
                if i >= 3:
                    samples[name].append(round(dt, 5))
    return samples


def latency(values: list[float]) -> Record:
    """中位数与向上取整近邻秩。"""
    return {
        "n": len(values),
        "p50": statistics.median(values),
        "p95": sorted(values)[math.ceil(0.95 * len(values)) - 1],
    }


def match(case: Case, mode: str) -> tuple[int, Record]:
    """预试只看热态延迟，禁用答案和分数选档。"""
    with ExitStack() as stack:
        group = {str(w): stack.enter_context(setup(case, w, mode)) for w in GRID if w > case.width}
        group["rule"] = stack.enter_context(setup(case, case.width, "rule"))
        pilot = times(group, case, 9, {})
        medians = {k: statistics.median(v) for k, v in pilot.items()}
        choice = min(
            (int(k) for k in group if k != "rule"),
            key=lambda w: (abs(medians[str(w)] - medians["rule"]), w),
        )
        return choice, {"samples": pilot, "medians": medians, "choice": choice}


def comparison(case: Case, mode: str, n: int) -> Record:
    """每题独立比较原宽、等行数、近似等时宽度和核心加 02。"""
    width, pilot = match(case, mode)
    with ExitStack() as stack:

        def build(w: int, kind: str) -> Arm:
            return stack.enter_context(setup(case, w, kind))

        group = {"rule": build(case.width, "rule"), "base": build(case.width, mode)}
        records = {k: audit(v, case) for k, v in group.items()}
        target = records["rule"]
        group["rows"] = build(case.width + target["extra_rows"], mode)
        group["time"] = build(width, mode)
        for name in ("rows", "time"):
            records[name] = audit(group[name], case)
        require(target["first_ids"] == records["base"]["first_ids"], "first pass drift")
        require(target["rows"] == records["rows"]["rows"], "row mismatch " + case.name)
        samples = times(group, case, n, records)
        for k, rec in records.items():
            rec.update(latency(samples[k]), ms=samples[k])
            diff = int(target["pass"]) - int(rec["pass"])
            rec["vs"] = {-1: "L", 0: "T", 1: "W"}[diff]
        ratio = records["time"]["p50"] / target["p50"]
        return {"pilot": pilot, "arms": records, "median_ratio": ratio, "near": 0.9 <= ratio <= 1.1}


def default_width(case: Case) -> Record:
    """恢复默认候选宽度，其余固定。只复验正确性与成本。"""
    result = {}
    for mode in ("core", "rule", "zero"):
        with setup(case, 240, mode) as arm:
            result[mode] = audit(arm, case)
    return result


def faults() -> list[Record]:
    """单独统计开查前过期和已读后超时，原题正确性与故障安全分开。"""
    records = []
    for case in (CASES[0], SCENARIOS[-1]):
        for mode in ("expired", "late"):
            with setup(case, case.width, mode) as arm:
                rec = audit(arm, case)
            late = mode == "late"
            outcome = rec["diag"]["outcome"]
            passed = (
                rec["body"] == [case.first]
                and rec["budget_ok"]
                and rec["attempt"] == rec["batch_sql"] == int(late)
                and not rec["added"]
                and not rec["delivered"]
                and outcome["budget"]["max_lookups"] == 0
                and (
                    rec["error"] == "TimeoutError" and rec["extra_rows"] > 0
                    if late
                    else outcome["reason"] == "budget_exhausted" and not rec["extra_rows"]
                )
            )
            records.append({"case": case.name, "safe": passed, "record": rec})
    return records


def summarize(rows: list[Record], kind: str) -> Record:
    """以题为分母，不将计时或审计的重复搜索计作独立问题。"""
    result = {}
    for name in ("rule", "base", "rows", "time"):
        records = [row[kind]["arms"][name] for row in rows]
        keys = (
            "pass",
            "old",
            "unsafe",
            "first",
            "rows",
            "search_sql",
            "attempt",
            "batch_sql",
            "empty",
            "extra_rows",
            "added",
            "delivered",
            "chars",
            "tokens",
        )
        result[name] = {
            **{k: sum(r[k] for r in records) for k in keys},
            **latency([ms for r in records for ms in r["ms"]]),
            **{
                v: [
                    row["case"]["name"]
                    for row, r in zip(rows, records, strict=True)
                    if r["vs"] == v
                ]
                for v in "WLT"
            },
            "failed": [
                row["case"]["name"] for row, r in zip(rows, records, strict=True) if not r["pass"]
            ],
            "budget_fail": sum(not r["budget_ok"] for r in records),
            "errors": sum(bool(r["error"]) for r in records),
        }
    return {"questions": len(rows), "near": sum(row[kind]["near"] for row in rows), "arms": result}


def main() -> None:
    """逐题输出完整审计记录，避免静默覆盖交接结果。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rounds", type=int, default=31)
    parser.add_argument("--out", type=Path, default=DIR / "rerun.json")
    args = parser.parse_args()
    require(args.rounds > 0 and not args.out.exists(), "positive rounds and fresh output required")
    require(os.getenv("PYTHONHASHSEED") == "0", "run with PYTHONHASHSEED=0")
    product = source_hash()
    records = []
    for case in SCENARIOS:
        http = comparison(case, "core", args.rounds)
        zero = comparison(case, "zero", args.rounds)
        normal = http["arms"]["rule"]
        replay = zero["arms"]["rule"]
        for key in ("hits", "attempt", "extra_rows", "added", "delivered", "first_ids"):
            require(normal[key] == replay[key], "replay disagreement " + case.name)
        records.append(
            {
                "case": asdict(case),
                "gold": GOLD[case.name],
                "messages": messages(case),
                "http": http,
                "injected": zero,
                "width240": default_width(case),
            }
        )
    data: dict[str, Any] = {
        "official_score": None,
        "python": platform.python_version(),
        "product_sha256": product,
        "rounds": args.rounds,
        "pilot": 9,
        "warmup": 3,
        "grid": GRID,
        "sources": {
            p.name: hashlib.sha256(p.read_bytes()).hexdigest()
            for p in (
                DIR / "probe.py",
                DIR / "run.py",
                Path("tests/test_recheck_02_replay.py"),
                Path("tests/support_state_support.py"),
            )
        },
        "faults": faults(),
        "results": records,
        "summary": {
            group: {key: summarize(part, key) for key in ("http", "injected")}
            for group, part in (
                ("M4", records[: len(CASES)]),
                ("public", records[len(CASES) :]),
                ("total", records),
            )
        },
    }
    require(source_hash() == product, "product changed")
    with args.out.open("x", encoding="utf8", newline="\n") as stream:
        json.dump(data, stream, ensure_ascii=False, indent=2)
        stream.write("\n")


if __name__ == "__main__":
    main()
