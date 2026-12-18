"""独立验收的按族配对统计，计分完全使用冻结 06 的判定。"""

from __future__ import annotations

import random
from collections import Counter
from statistics import fmean

from accept import ARMS, CORE, JOBS, Json

from benchmarks.memory_api.compare import compare_runs
from benchmarks.memory_api.spec import CaseGold, CaseSpec
from benchmarks.memory_api.verdicts import CaseVerdict

Bundle = tuple[list[CaseVerdict], list[Json]]
SEED = 20261216
DRAWS = 10000
PRIORITY = [
    ("new_full", "old_full"),
    (f"new_{CORE}", f"old_{CORE}"),
    ("new_core_02", f"new_{CORE}"),
    ("new_core_03", f"new_{CORE}"),
    ("new_core_02", "old_core_02"),
    ("new_core_03", "old_core_03"),
]


def contrasts() -> list[tuple[str, str]]:
    """逐项列出候选和参照，保留主比较优先顺序。"""
    pairs = PRIORITY.copy()
    pairs.extend((f"new_{arm}", f"old_{arm}") for arm in ARMS)
    for prefix in ("old", "new"):
        core = f"{prefix}_{CORE}"
        pairs.append((core, f"{prefix}_baseline"))
        pairs.extend((f"{prefix}_{arm}", core) for arm in ARMS if arm not in (CORE, "baseline"))
    return list(dict.fromkeys(pairs))


def interval(deltas: dict[str, float]) -> Json:
    """以整族配对差值为抽样单位，取最近秩端点并逐族做删除分析。"""
    rng = random.Random(SEED)
    values = [deltas[k] for k in sorted(deltas)]
    draws = sorted(fmean(rng.choices(values, k=len(values))) for _ in range(DRAWS))
    leave = {
        k: fmean(v for other, v in deltas.items() if other != k) for k in deltas if len(deltas) > 1
    }
    return {
        "delta": fmean(values),
        "ci95": [draws[249], draws[9749]],
        "leave_one_out": leave,
    }


def paired(ref: Bundle, alt: Bundle, families: dict[str, str]) -> Json:
    """计算每个题族和全部题对的胜负平，逐题列出变化。"""
    result = compare_runs(ref[0], alt[0], ref[1], alt[1])
    assert result["comparable"], result.get("reason")
    scores = result["per_case"]
    assert scores.keys() == families.keys()
    grouped: Json = {}
    deltas: dict[str, float] = {}
    for family in sorted(set(families.values())):
        count = Counter(v for cid, v in scores.items() if families[cid] == family)
        grouped[family] = [count["W"], count["L"], count["tie"]]
        deltas[family] = (count["W"] - count["L"]) / sum(count.values())
    wins = result["fixed"]
    losses = result["broken"]
    assert wins - losses == sum(v.passed for v in alt[0]) - sum(v.passed for v in ref[0])
    return {
        "comparable": True,
        **interval(deltas),
        "wins": wins,
        "losses": losses,
        "ties": len(families) - wins - losses,
        "both_correct": result["both_correct"],
        "both_wrong": result["both_wrong"],
        "per_family_wlt": grouped,
        "changed_searches": result["response_change"]["changed_probes"],
        "compared_searches": result["response_change"]["compared_probes"],
        "won": [k for k, v in scores.items() if v == "W"],
        "lost": [k for k, v in scores.items() if v == "L"],
        "probe_regressions": result["regressions"],
    }


def describe(
    entry: Json, verdicts: list[CaseVerdict], families: dict[str, str], gold: dict[str, CaseGold]
) -> Json:
    """从检索点判定区分未返回、缺部分组、缺全部组，按族统计整对通过。"""
    groups = Counter(families.values())
    tally = Counter(families[v.case_id] for v in verdicts if v.passed)
    probes = [p for v in verdicts for p in v.probes]
    required = [p for p in probes if p.required_total]
    annotations = [getattr(gold[p.case_id], p.side).probes[p.probe_id] for p in probes]
    measures = {
        k: [v["numerator"], v["denominator"], v["value"]] for k, v in entry["metrics"].items()
    }
    missing = sum(bool(p.missing_groups) for p in required)
    no_groups = sum(len(p.missing_groups) == p.required_total for p in required)
    empty = sum(not p.hit_count and p.verdict not in {"error", "missing"} for p in required)
    assert missing == len(required) - measures["required_complete_rate"][0]
    assert measures["paired_both_correct_rate"][:2] == [sum(tally.values()), len(families)]
    return {
        "passed": sum(tally.values()),
        "total": len(families),
        "macro": fmean(tally[g] / groups[g] for g in sorted(groups)),
        "family_passed": {g: tally[g] for g in sorted(groups)},
        "failures": [v.case_id for v in verdicts if not v.passed],
        "operations": entry["operations"],
        "databases": entry["databases"],
        "features": entry["features"],
        "archive_sha256": entry["archive"],
        "measures": measures,
        "required_missing": [missing, len(required)],
        "required_none": [no_groups, len(required)],
        "required_empty": [empty, len(required)],
        "missing_groups": [
            sum(len(p.missing_groups) for p in required),
            sum(p.required_total for p in required),
        ],
        "foreign_marked": sum(bool(p.forbidden_foreign) for p in annotations),
        "scope_marked": sum(bool(p.forbidden_scoped) for p in annotations),
        "citations": entry["citations"],
        "annotations": [
            {
                "key": [p.case_id, p.side, p.probe_id],
                "family": families[p.case_id],
                "foreign": bool(a.forbidden_foreign),
                "stale": bool(a.forbidden_current),
                "scope": bool(a.forbidden_scoped),
                "view": a.view,
                "limit": bool(a.limit_tokens),
            }
            for p, a in zip(probes, annotations, strict=True)
        ],
        "stale_marked": sum(bool(p.forbidden_current) for p in annotations),
    }


def summarize(
    cases: list[CaseSpec],
    gold: dict[str, CaseGold],
    bundles: dict[str, Bundle],
    entries: dict[str, Json],
    smoke: bool,
) -> Json:
    """按预注册协议统计全部组，无效组只提供描述，不生成区间。"""
    families = {c.case_id: c.family for c in cases}
    groups = dict(sorted(Counter(families.values()).items()))
    arms = {j: describe(entries[j], bundles[j][0], families, gold) for j in JOBS}
    comparisons: Json = {}
    for alt, ref in contrasts():
        key = f"{alt}_vs_{ref}"
        if smoke and alt.startswith("new_") and ref.startswith("old_"):
            assert arms[alt]["failures"] == arms[ref]["failures"]
            assert [r["response_digest"] for r in bundles[alt][1]] == [
                r["response_digest"] for r in bundles[ref][1]
            ]
        incomplete = [j for j in (alt, ref) if arms[j]["measures"]["run_incomplete"][0]]
        if incomplete:
            comparisons[key] = {"comparable": False, "incomplete": incomplete}
            continue
        result = paired(bundles[ref], bundles[alt], families)
        assert abs(result["delta"] - (arms[alt]["macro"] - arms[ref]["macro"])) < 1e-12
        comparisons[key] = result
    return {
        "families": list(groups),
        "family_sizes": groups,
        "seed": SEED,
        "draws": DRAWS,
        "arms": arms,
        "comparisons": comparisons,
    }
