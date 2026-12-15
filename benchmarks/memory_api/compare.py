"""实验组对照与从原始记录重算判定。

`verdicts_from_records` 只依赖落盘的逐条记录, 保证汇总数字可以重算;
`compare_runs` 给出改对、改错、都对、都错、待审/失败与独立新缺陷数量。
"""

from __future__ import annotations

from typing import Any

from benchmarks.memory_api.judge import CaseVerdict, judge_case
from benchmarks.memory_api.spec import CaseGold, CaseSpec
from benchmarks.memory_api.stats import paired_summary


def verdicts_from_records(
    cases: list[CaseSpec],
    gold: dict[str, CaseGold],
    records: list[dict[str, Any]],
) -> list[CaseVerdict]:
    """只用逐条原始记录重新判定（用于校验汇总可重算）。"""
    by_case: dict[str, dict[str, dict[str, list[dict[str, Any]]]]] = {}
    errors: dict[str, dict[str, dict[str, str]]] = {}
    for record in records:
        if record.get("op") != "search":
            continue
        case_id = str(record["case_id"])
        side = str(record["side"])
        by_case.setdefault(case_id, {}).setdefault(side, {})[str(record["probe_id"])] = list(
            record.get("hits", [])
        )
        if record.get("error"):
            errors.setdefault(case_id, {}).setdefault(side, {})[str(record["probe_id"])] = str(
                record["error"]
            )
    verdicts: list[CaseVerdict] = []
    for case in cases:
        entry = gold[case.case_id]
        case_hits = by_case.get(case.case_id, {})
        case_errors = errors.get(case.case_id, {})
        verdicts.append(
            judge_case(
                case,
                entry,
                case_hits.get("left", {}),
                case_hits.get("right", {}),
                case_errors.get("left", {}),
                case_errors.get("right", {}),
            )
        )
    return verdicts

def _signature(case_id: str, side: str, probe_id: str, reasons: tuple[str, ...]) -> str:
    """缺陷签名: 用于统计「独立新缺陷数量」。"""
    category = "|".join(sorted({reason.split(":")[0] for reason in reasons}))
    return f"{case_id}/{side}/{probe_id}:{category}"

def _probe_map(verdict: CaseVerdict) -> dict[tuple[str, str], Any]:
    """把题级判定展开成 (侧, 检索点) 索引。"""
    return {(probe.side, probe.probe_id): probe for probe in verdict.probes}

def _response_map(records: list[dict[str, Any]]) -> dict[tuple[str, str, str], str | None]:
    """检索点 → 响应摘要, 用于判断「返回结果是否变化」。"""
    mapping: dict[tuple[str, str, str], str | None] = {}
    for record in records:
        if record.get("op") != "search":
            continue
        key = (
            str(record["case_id"]),
            str(record["side"]),
            str(record["probe_id"]),
        )
        mapping[key] = record.get("response_digest")
    return mapping


def response_change(
    baseline_records: list[dict[str, Any]], candidate_records: list[dict[str, Any]]
) -> dict[str, Any]:
    """逐检索点比较两次运行的返回结果。

    全部一致说明「开关打开但行为没变」——功能未触发或未接线, 不能算收益。
    """
    baseline = _response_map(baseline_records)
    candidate = _response_map(candidate_records)
    shared = sorted(set(baseline) & set(candidate))
    unchanged = [key for key in shared if baseline[key] == candidate[key]]
    changed = [key for key in shared if baseline[key] != candidate[key]]
    return {
        "compared_probes": len(shared),
        "unchanged_probes": len(unchanged),
        "changed_probes": len(changed),
        "changed_detail": [
            {
                "case_id": key[0],
                "side": key[1],
                "probe_id": key[2],
                "baseline_digest": baseline[key],
                "candidate_digest": candidate[key],
            }
            for key in changed
        ],
        "module_triggered": bool(changed),
        "conclusion": (
            "返回结果发生变化: 开关已生效, 可继续比较改对/改错"
            if changed
            else "返回结果完全一致: 开关未生效（功能未触发或未接线）, 不构成收益"
        ),
    }


def compare_runs(
    baseline: list[CaseVerdict],
    candidate: list[CaseVerdict],
    baseline_records: list[dict[str, Any]] | None = None,
    candidate_records: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """实验组与基线逐题对照（改对 / 改错 / 都对 / 都错 / 无变化等）。"""
    base_map = {verdict.case_id: verdict for verdict in baseline}
    cand_map = {verdict.case_id: verdict for verdict in candidate}
    categories = {
        "fixed": 0,
        "broken": 0,
        "both_correct": 0,
        "both_wrong": 0,
        "pending_or_error": 0,
        "not_executed": 0,
    }
    regressions: list[dict[str, Any]] = []
    new_defects: set[str] = set()
    base_defects: set[str] = set()
    for case_id, base in base_map.items():
        cand = cand_map.get(case_id)
        if cand is None:
            categories["not_executed"] += 1
            continue
        base_probes = _probe_map(base)
        cand_probes = _probe_map(cand)
        for key, base_probe in base_probes.items():
            cand_probe = cand_probes.get(key)
            if cand_probe is None:
                continue
            if base_probe.passed and not cand_probe.passed:
                new_defects.add(
                    _signature(case_id, key[0], key[1], cand_probe.reasons)
                )
                regressions.append(
                    {
                        "case_id": case_id,
                        "side": key[0],
                        "probe_id": key[1],
                        "from": "pass",
                        "to": cand_probe.verdict,
                        "reasons": list(cand_probe.reasons),
                    }
                )
            elif not base_probe.passed and cand_probe.passed:
                continue
            elif not base_probe.passed and not cand_probe.passed:
                base_defects.add(_signature(case_id, key[0], key[1], base_probe.reasons))
        if base.passed and cand.passed:
            categories["both_correct"] += 1
        elif base.passed and not cand.passed:
            categories["broken"] += 1
        elif not base.passed and cand.passed:
            categories["fixed"] += 1
        elif any(probe.verdict in ("pending", "error") for probe in cand.probes):
            categories["pending_or_error"] += 1
        else:
            categories["both_wrong"] += 1
    payload: dict[str, Any] = {
        **categories,
        "regressions": regressions,
        "regression_count": categories["broken"],
        "new_defect_count": len(new_defects - base_defects),
        "new_defects": sorted(new_defects - base_defects),
    }
    shared_ids = [case_id for case_id in base_map if case_id in cand_map]
    payload["paired_stats"] = paired_summary(
        [bool(base_map[case_id].passed) for case_id in shared_ids],
        [bool(cand_map[case_id].passed) for case_id in shared_ids],
    )
    if baseline_records is not None and candidate_records is not None:
        payload["response_change"] = response_change(baseline_records, candidate_records)
    return payload
