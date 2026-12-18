"""以当前进程的冻结评测器执行一组，或只读复核全部原始归档。"""

from __future__ import annotations

import gzip
import json
import os
import sys
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from accept import JOBS, Json, contract, inputs, policy, read, sha, validate, write
from paired import summarize
from render_report import render

import dmsa
from benchmarks.memory_api import spec
from benchmarks.memory_api.cli_run import _run_once, all_metrics
from benchmarks.memory_api.compare import verdicts_from_records
from benchmarks.memory_api.verbatim import check_records
from benchmarks.memory_api.verdicts import CaseVerdict

Rows = list[dict[str, Any]]
Bundle = tuple[list[CaseVerdict], Rows]


def load(output: Path, job: str) -> tuple[Json, list[spec.CaseSpec], dict[str, spec.CaseGold]]:
    """校验实际导入位置、摘要、题单规模及题号与答案关系。"""
    root = Path.cwd().resolve()
    info = read(output / "manifest.json")
    assert Path(dmsa.__file__).resolve().is_relative_to(root / "src")
    assert Path(spec.__file__).resolve().is_relative_to(root / "benchmarks")
    assert os.environ["PYTHONHASHSEED"] == "0"
    source = info["sources"][JOBS.get(job, "old")]
    assert validate(root, source) == info["evaluation"]
    assert all(info[k] == v for k, v in contract(info["smoke"], root).items())
    src, target = inputs(info["smoke"], root)
    assert [sha(src), sha(target)] == info["inputs"]
    cases, gold = spec.load_cases(src), spec.load_gold(target)
    spec.match_gold(cases, gold)
    if info["smoke"]:
        assert len(cases) == 25
    else:
        assert len(cases) == 120
        counts = Counter(c.family for c in cases)
        assert len(counts) == 12
        assert set(counts.values()) == {10}
    return info, cases, gold


def metrics(verdicts: list[CaseVerdict], rows: Rows) -> Json:
    """重新统计全部指标，包含逐字核验。"""
    return {m.name: m.to_dict() for m in all_metrics(verdicts, rows, check_records(rows))}


def run(
    output: Path,
    job: str,
    cases: list[spec.CaseSpec],
    gold: dict[str, spec.CaseGold],
) -> None:
    """每题两侧建独立空库，读回开关并保留逐请求原文和全部逐题判定。"""
    env = {f"DMSA_FEATURE_{k.upper()}": str(v) for k, v in policy(job).items()}
    with TemporaryDirectory(prefix="accept-db-") as tmp:
        folder = Path(tmp)
        assert not any(folder.iterdir())
        rows, verdicts, actual = _run_once(cases, gold, folder, env)
        databases = len(list(folder.glob("*.sqlite")))
        assert databases == 2 * len(cases)
    archive = output / f"{job}.json.gz"
    with gzip.open(archive, "xt", encoding="utf8", compresslevel=5) as stream:
        json.dump(rows, stream, ensure_ascii=False)
    assert actual == policy(job)
    write(
        output / f"{job}.json",
        {
            "arm": job,
            "features": actual,
            "snapshot": sha(Path("snapshot.json")),
            "manifest": sha(output / "manifest.json"),
            "archive": sha(archive),
            "run_id": rows[0]["run_id"],
            "pid": os.getpid(),
            "databases": databases,
            "operations": len(rows),
            "cases": [v.to_dict() for v in verdicts],
            "metrics": metrics(verdicts, rows),
            "official_score": None,
        },
    )
    sys.stdout.write(f"{job}: {len(cases)} pairs, {len(rows)} operations\n")


def recount(
    output: Path,
    info: Json,
    cases: list[spec.CaseSpec],
    gold: dict[str, spec.CaseGold],
) -> Json:
    """独立进程复读压缩记录，用冻结题目、金标、五项策略复核原判。"""
    manifest = sha(output / "manifest.json")
    bundles: dict[str, Bundle] = {}
    entries: dict[str, Json] = {}
    digests: Json = {}
    runs: set[str] = set()
    for job, label in JOBS.items():
        path = output / f"{job}.json"
        entry = read(path)
        assert entry["arm"] == job
        assert entry["features"] == policy(job)
        assert entry["manifest"] == manifest
        assert entry["official_score"] is None
        assert entry["snapshot"] == info["sources"][label]
        assert entry["run_id"]
        assert entry["run_id"] not in runs
        runs.add(entry["run_id"])
        archive = output / f"{job}.json.gz"
        assert sha(archive) == entry["archive"]
        with gzip.open(archive, "rt", encoding="utf8") as stream:
            rows: Rows = json.load(stream)
        assert entry["operations"] == len(rows)
        assert len(rows) == len(spec.operation_plan(cases))
        assert entry["databases"] == 2 * len(cases)
        assert sum(bool(r.get("db_bytes")) for r in rows) == 2 * len(cases)
        verdicts = verdicts_from_records(
            cases,
            gold,
            rows,
            expected_policy=policy(job),
            expected_run=entry["run_id"],
        )
        assert len(verdicts) == len(cases)
        assert [v.to_dict() for v in verdicts] == entry["cases"]
        assert metrics(verdicts, rows) == entry["metrics"]
        cited: dict[tuple[str, str, str], list[bool]] = {}
        for hit in check_records(rows):
            coord = (hit.case_id, hit.side, hit.probe_id)
            cited.setdefault(coord, []).append(
                hit.verbatim and (not hit.range_checked or hit.range_ok)
            )
        entry["citations"] = []
        for v in verdicts:
            for p in v.probes:
                valid = cited.get((p.case_id, p.side, p.probe_id), [])
                assert len(valid) == p.hit_count
                entry["citations"].append(bool(valid) and all(valid))
        entries[job] = entry
        bundles[job] = verdicts, rows
        digests[job] = sha(path)
    return {
        "official_score": None,
        "manifest_sha256": manifest,
        "entry_sha256": digests,
        "all_recomputed": True,
        "smoke": info["smoke"],
        "inputs": info["inputs"],
        "sources": info["sources"],
        **summarize(cases, gold, bundles, entries, info["smoke"]),
    }


def main(output: Path, job: str) -> None:
    """执行、首轮汇总与只读复核分别处理。"""
    info, cases, gold = load(output, job)
    if job in JOBS:
        run(output, job, cases, gold)
        return
    assert job in ("summarize", "verify")
    results = recount(output, info, cases, gold)
    path = output / "results.json"
    report = output / "report.md"
    text = render(results)
    if job == "summarize":
        write(path, results)
        with report.open("x", encoding="utf8", newline="\n") as stream:
            stream.write(text)
    else:
        assert results == read(path)
        assert text == report.read_text("utf8")
    sys.stdout.write(f"recomputed {len(JOBS)} groups; results SHA-256 {sha(path)}\n")


if __name__ == "__main__":
    if not __debug__:
        sys.exit("禁止跳过校验")
    main(Path(sys.argv[1]), sys.argv[2])
