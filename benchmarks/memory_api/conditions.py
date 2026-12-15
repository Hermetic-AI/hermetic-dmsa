"""实验条件登记表。

开发手册要求每组实验都留下: 原始记忆输入、记忆写入顺序、查询内容、实验变量、
对照条件、预期行为、禁止出现的结果、实际返回结果、判分依据、失败原因与运行
成本。本模块把这些信息从**题目、答案与逐条记录**三处拼成一份可核对的登记,
落盘为 ``conditions.jsonl``。

登记只做**搬运与索引**, 不做判断: 判定来自评分器, 这里只把判定结果挂上去。
"""

from __future__ import annotations

from typing import Any

from benchmarks.memory_api.spec import CaseGold, CaseSpec
from benchmarks.memory_api.verdicts import CaseVerdict


def _side_condition(
    case: CaseSpec, side: str, gold: CaseGold, records: list[dict[str, Any]]
) -> dict[str, Any]:
    """一侧的登记: 输入、顺序、查询、预期、禁止项、实际返回与成本。"""
    adds = list(case.left.adds) if side == "left" else list(case.right.adds)
    searches = list(case.left.searches) if side == "left" else list(case.right.searches)
    side_gold = gold.left if side == "left" else gold.right
    expected: list[str] = []
    forbidden: list[str] = []
    for probe_id, probe_gold in sorted(side_gold.probes.items()):
        for group in probe_gold.required:
            expected.append(f"{probe_id}: 需要 {' 或 '.join(group)}")
        for value in probe_gold.forbidden_current:
            forbidden.append(f"{probe_id}: 旧值 {value} 不得作现行结论")
        for value in probe_gold.forbidden_scoped:
            forbidden.append(f"{probe_id}: 不得出现其他作用域的 {value}")
        for value in probe_gold.forbidden_foreign:
            forbidden.append(f"{probe_id}: 不得出现他人/他库的 {value}")
        for token in probe_gold.limit_tokens:
            forbidden.append(f"{probe_id}: 限制语 {token} 必须保留")
    actual: list[dict[str, Any]] = []
    cost = {"latency_ms": 0.0, "context_chars": 0, "requests": 0, "db_bytes": 0}
    for record in records:
        if record.get("side") != side:
            continue
        cost["requests"] += 1
        cost["latency_ms"] += float(record.get("latency_ms", 0.0))
        if record.get("op") == "search":
            cost["context_chars"] += sum(
                len(str(hit.get("content", ""))) for hit in record.get("hits", [])
            )
        if record.get("op") == "search":
            actual.append(
                {
                    "probe_id": record.get("probe_id"),
                    "request": record.get("request"),
                    "status_code": record.get("status_code"),
                    "hit_count": record.get("hit_count"),
                    "hits": record.get("hits", []),
                    "error": record.get("error"),
                }
            )
    cost["latency_ms"] = round(cost["latency_ms"], 3)
    return {
        "side": side,
        "writes_in_order": [
            {"request_id": add["request_id"], "content": add["messages"][0]["content"]}
            for add in adds
        ],
        "queries": [
            {"probe_id": item["probe_id"], "request": item["request"]} for item in searches
        ],
        "expected_behavior": expected,
        "forbidden_results": forbidden,
        "actual_results": actual,
        "cost": cost,
    }


def build_registry(
    cases: list[CaseSpec],
    gold: dict[str, CaseGold],
    verdicts: list[CaseVerdict],
    records: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """生成全部实验的登记表。"""
    by_case = {verdict.case_id: verdict for verdict in verdicts}
    registry: list[dict[str, Any]] = []
    for case in cases:
        entry = gold[case.case_id]
        verdict = by_case.get(case.case_id)
        case_records = [
            record for record in records if record.get("case_id") == case.case_id
        ]
        registry.append(
            {
                "case_id": case.case_id,
                "family": case.family,
                "directions": list(case.directions),
                "experimental_variable": case.variable,
                "control_condition": (
                    "两侧只有上述变量不同; 其余输入、写入顺序、查询集合、可见版本、"
                    "权限与作用域、检索配置与 top_k 完全一致"
                ),
                "expected_relation": case.relation,
                "left": _side_condition(case, "left", entry, case_records),
                "right": _side_condition(case, "right", entry, case_records),
                "judgement": {
                    "passed": bool(verdict.passed) if verdict else None,
                    "reasons": list(verdict.reasons) if verdict else [],
                    "probes": [
                        {
                            "side": probe.side,
                            "probe_id": probe.probe_id,
                            "verdict": probe.verdict,
                            "reasons": list(probe.reasons),
                        }
                        for probe in (verdict.probes if verdict else [])
                    ],
                    "failure_reason": (
                        "; ".join(
                            f"{probe.side}/{probe.probe_id}: {probe.verdict}"
                            for probe in (verdict.probes if verdict else [])
                            if not probe.passed
                        )
                        if verdict
                        else ""
                    ),
                },
            }
        )
    return registry


__all__ = ["build_registry"]
