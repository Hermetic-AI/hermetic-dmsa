"""从逐请求归档独立重算，再用整族配对抽样比较各策略。"""

from __future__ import annotations

import gzip
import json
import random
import sys
from collections import Counter
from pathlib import Path
from statistics import fmean
from typing import Any

from m5_run import ARMS, HERE, SWITCHES, content, sha, store

from benchmarks.memory_api.cli_run import all_metrics
from benchmarks.memory_api.compare import compare_runs, verdicts_from_records
from benchmarks.memory_api.spec import load_cases, load_gold, match_gold
from benchmarks.memory_api.verbatim import check_records
from benchmarks.memory_api.verdicts import CaseVerdict

Rows = list[dict[str, Any]]
Bundle = tuple[list[CaseVerdict], Rows]
CORE = "core_01_05"


def interval(deltas: list[float]) -> dict[str, Any]:
    """每次有放回抽取同等数量的完整题族。输出比例差，区间端点取最近秩。"""
    rng = random.Random(20261216)
    count = len(deltas)
    draws = sorted(fmean(rng.choices(deltas, k=count)) for _ in range(10000))
    omitted = [fmean(deltas[:i] + deltas[i + 1 :]) for i in range(count)] if count > 1 else []
    return {"delta": fmean(deltas), "ci95": [draws[249], draws[9749]], "leave_one_out": omitted}


def paired(ref: Bundle, alt: Bundle, families: dict[str, str]) -> dict[str, Any]:
    """要求原始记录和计划可比，验证逐题胜负对应整组结果。"""
    c = compare_runs(ref[0], alt[0], ref[1], alt[1])
    assert c["comparable"], c.get("reason")
    by_family = {}
    deltas = []
    for family in sorted(set(families.values())):
        scores = Counter(score for key, score in c["per_case"].items() if families[key] == family)
        by_family[family] = [scores["W"], scores["L"], scores["tie"]]
        deltas.append((scores["W"] - scores["L"]) / sum(scores.values()))
    delta = sum(x.passed for x in alt[0]) - sum(x.passed for x in ref[0])
    assert delta == c["fixed"] - c["broken"]
    return {
        **interval(deltas),
        "wins": c["fixed"],
        "losses": c["broken"],
        "ties": len(families) - c["fixed"] - c["broken"],
        "per_family_wlt": by_family,
        "changed_searches": c["response_change"]["changed_probes"],
        "won": [k for k, v in c["per_case"].items() if v == "W"],
        "lost": [k for k, v in c["per_case"].items() if v == "L"],
    }


def review(output: Path) -> dict[str, Any]:
    """按注册开关和同一份题单复算每条记录，完整性异常不产生可比较结果。"""
    manifest = content(output / "manifest.json")
    assert manifest["arms"] == ARMS
    assert manifest["runner"] == sha(HERE / "m5_run.py")
    assert manifest["analysis"] == sha(Path(__file__))
    src, target = Path(manifest["cases"]), Path(manifest["gold"])
    if not manifest["smoke"]:
        approved = content(HERE / "approval.json")
        assert approved["approved"] is True
        assert all(approved[k] == manifest[k] for k in ("inputs", "runner", "analysis"))
    assert manifest["inputs"] == [sha(src), sha(target)]
    cases, gold = load_cases(src), load_gold(target)
    if manifest["smoke"]:
        cases = cases[:3]
        gold = {c.case_id: gold[c.case_id] for c in cases}
    match_gold(cases, gold)
    families = {c.case_id: c.family for c in cases}
    groups = sorted(set(families.values()))
    arms = {}
    bundles: dict[str, Bundle] = {}
    for name, flags in ARMS.items():
        entry = content(output / f"{name}.json")
        archive = output / f"{name}.json.gz"
        assert sha(archive) == entry["archive_sha256"]
        with gzip.open(archive, "rt", encoding="utf8") as stream:
            rows = json.load(stream)
        policy = {k: int(v) for k, v in zip(SWITCHES, flags, strict=True)}
        assert entry["features"] == policy
        assert entry["families"] == families
        verdicts = verdicts_from_records(
            cases, gold, rows, expected_policy=policy, expected_run=entry["run_id"]
        )
        assert [v.to_dict() for v in verdicts] == entry["cases"]
        assert not any(v.integrity for v in verdicts)
        metrics = {m.name: m.to_dict() for m in all_metrics(verdicts, rows, check_records(rows))}
        assert metrics == entry["metrics"]
        assert metrics["run_incomplete"]["numerator"] == 0, name
        tally = Counter(families[v.case_id] for v in verdicts if v.passed)
        counts = Counter(families.values())
        arms[name] = {
            "passed": sum(tally.values()),
            "total": len(cases),
            "macro": fmean(tally[f] / counts[f] for f in groups),
            "family_passed": [tally[g] for g in groups],
            "operations": len(rows),
            "features": policy,
            "archive_sha256": sha(archive),
            "measures": {
                k: [v["numerator"], v["denominator"], v["value"]] for k, v in metrics.items()
            },
            "failures": [v.case_id for v in verdicts if not v.passed],
        }
        bundles[name] = verdicts, rows

    comparisons = {}
    for name in ARMS:
        if name == CORE:
            continue
        reference = "full" if name.startswith("minus_") else CORE
        if name == "before_off":
            reference = "baseline"
        comparisons[f"{name}_vs_{reference}"] = paired(bundles[reference], bundles[name], families)
    comparisons["core_02_vs_core_03"] = paired(bundles["core_03"], bundles["core_02"], families)
    comparisons["core_01_05_vs_baseline"] = paired(bundles["baseline"], bundles[CORE], families)
    return {
        "official_score": None,
        "smoke": manifest["smoke"],
        "families": groups,
        "family_sizes": dict(Counter(families.values())),
        "manifest_sha256": sha(output / "manifest.json"),
        "inputs": manifest["inputs"],
        "sources": manifest["sources"],
        "runner": manifest["runner"],
        "analysis": manifest["analysis"],
        "all_recomputed": True,
        "arms": arms,
        "comparisons": comparisons,
    }


if __name__ == "__main__":
    if not __debug__:
        sys.exit("校验需要启用断言")
    result = review(Path(sys.argv[1]))
    store(Path(sys.argv[2]), result)
    for key, value in result["arms"].items():
        sys.stdout.write(f"{key} {value['passed']}/{value['total']}\n")
