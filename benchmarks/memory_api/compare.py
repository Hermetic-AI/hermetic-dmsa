"""实验组对照与从原始记录重算判定。

`verdicts_from_records` 只依赖落盘的逐条记录, 保证汇总数字可以重算;
`compare_runs` 给出改对、改错、都对、都错、待审/失败与独立新缺陷数量。
"""

from __future__ import annotations

from dataclasses import asdict, replace
from typing import Any

from benchmarks.memory_api.arms import POLICY_SWITCHES
from benchmarks.memory_api.judge import CaseVerdict, judge_case
from benchmarks.memory_api.spec import CaseGold, CaseSpec, digest, operation_plan, valid_response
from benchmarks.memory_api.stats import paired_summary


def verdicts_from_records(
    cases: list[CaseSpec],
    gold: dict[str, CaseGold],
    records: list[dict[str, Any]],
    *,
    expected_policy: dict[str, int] | None = None,
    expected_run: str | None = None,
) -> list[CaseVerdict]:
    """按冻结顺序核对全卷，结构错位拒绝对齐，接口错误保留所在题的分母。"""
    plan = operation_plan(cases)
    first = records[0] if records else {}
    policy = expected_policy if expected_policy is not None else first.get("policy")
    run = expected_run or first.get("run_id")
    problem = ""
    if len({c.case_id for c in cases}) != len(cases):
        problem = "题号重复"
    elif len(plan) != len(records):
        problem = f"操作数量不符: {len(records)}/{len(plan)}"
    elif (
        not run
        or not isinstance(policy, dict)
        or set(policy) != set(POLICY_SWITCHES)
        or any(type(x) is not int or x not in (0, 1, 2) for x in policy.values())
    ):
        problem = "缺少运行编号或五项策略"
    hits: dict[tuple[str, str], dict[str, list[dict[str, Any]]]] = {}
    errors: dict[tuple[str, str], dict[str, str]] = {}
    invalid: dict[str, str] = {}
    for pos, (op, row) in enumerate(zip(plan, records, strict=False)):
        if problem:
            break
        if (
            any(row.get(k) != v for k, v in op.items())
            or digest(row.get("request")) != op["request_digest"]
        ):
            problem = f"操作顺序或请求不符: {pos} {op}"
            break
        if (
            row.get("run_id") != run
            or row.get("policy") != policy
            or row.get("features") != policy
            or row.get("config_digest") != digest(policy)
        ):
            problem = f"运行或配置不符: {pos}"
            break
        cid = op["case_id"]
        key = (cid, op["side"])
        if not valid_response(row):
            reason = (
                f"{op['side']}/{op['op']}[{op['index']}] "
                f"{row.get('status_code')} {row.get('error') or '响应无效'}"
            )
            invalid[cid] = reason
            if op["op"] == "search":
                errors.setdefault(key, {})[op["probe_id"]] = reason
            else:
                for query in plan:
                    if (query["case_id"], query["side"]) == key and query["op"] == "search":
                        errors.setdefault(key, {})[query["probe_id"]] = reason
        elif op["op"] == "search":
            hits.setdefault(key, {})[op["probe_id"]] = row["hits"]
    proof = digest(records)
    contract = digest([plan, [asdict(gold[c.case_id]) for c in cases]])
    result = []
    for case in cases:
        cid = case.case_id
        left, right = (cid, "left"), (cid, "right")
        v = judge_case(
            case,
            gold[cid],
            {} if problem else hits.get(left, {}),
            {} if problem else hits.get(right, {}),
            errors.get(left),
            errors.get(right),
        )
        issue = problem or invalid.get(cid, "")
        result.append(
            replace(
                v,
                passed=v.passed and not issue,
                reasons=((issue, *v.reasons) if issue else v.reasons),
                integrity=issue,
                plan_digest=contract,
                evidence_digest=proof,
            )
        )
    return result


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
            else "返回结果完全一致: 未观察到响应变化, 不构成收益"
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
    for group, rows in ((baseline, baseline_records), (candidate, candidate_records)):
        proof = digest(rows)
        if (
            not rows
            or not group
            or len(group) != len(base_map)
            or base_map.keys() != cand_map.keys()
            or len(cand_map) != len(candidate)
            or {r.get("case_id") for r in rows} != set(base_map)
            or any(
                v.integrity
                or v.evidence_digest != proof
                or not v.plan_digest
                or v.plan_digest != baseline[0].plan_digest
                for v in group
            )
        ):
            return {
                "comparable": False,
                "reason": "题目、答案、记录或运行完整性未核实",
                "paired_stats": None,
            }
    if any(p.verdict == "pending" for v in (*baseline, *candidate) for p in v.probes):
        return {"comparable": False, "reason": "存在未决检索点", "paired_stats": None}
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
                new_defects.add(_signature(case_id, key[0], key[1], cand_probe.reasons))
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
        else:
            categories["both_wrong"] += 1
    payload: dict[str, Any] = {
        "comparable": True,
        "per_case": {
            k: ("tie" if v.passed == cand_map[k].passed else "L" if v.passed else "W")
            for k, v in base_map.items()
        },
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
