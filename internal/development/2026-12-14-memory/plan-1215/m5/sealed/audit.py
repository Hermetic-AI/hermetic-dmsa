"""离线复算及权限复核，不导出题面、金标、用户或实际命中。"""

from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path

from guard import POLICY, Json, require, sha

from benchmarks.memory_api.cli_run import all_metrics
from benchmarks.memory_api.compare import verdicts_from_records
from benchmarks.memory_api.spec import CaseGold, CaseSpec, digest, operation_plan
from benchmarks.memory_api.verbatim import check_records
from dmsa.memory import estimate_tokens

HEADER = re.compile(r"^\s*\[request=([^\s\]]+) session=([^\s\]]+)")


def check_access(records: list[Json], gold: dict[str, CaseGold], options: Json) -> Json:
    """检查返回的来源头能否追溯至同侧同用户同仓写入，另查显式跨用户挑战。"""
    counts: Counter[str] = Counter()
    rows: dict[tuple[str, str, str, str], tuple[str, str]] = {}
    for record in records:
        request = record["request"]
        side = record["case_id"], record["side"]
        owner = request["user_id"], request.get("repo", "")
        if record["op"] == "add":
            rows[(side[0], side[1], request["request_id"], request["session_id"])] = owner
            continue
        probe = getattr(gold[side[0]], side[1]).probes[record["probe_id"]]
        counts["foreign_gold_searches"] += int(bool(probe.forbidden_foreign))
        counts["scope_gold_searches"] += int(bool(probe.forbidden_scoped))
        counts["stale_gold_searches"] += int(bool(probe.forbidden_current))
        challenge = any(k[:2] == side and v != owner for k, v in rows.items())
        counts["mixed_owner_searches"] += int(challenge)
        counts["searched"] += 1
        counts["request_options"] += int(bool(request.get("options")))
        counts["revision_filters"] += int("known_at_revision" in request)
        counts["date_filters"] += int("valid_at" in request)
        hits = record["hits"]
        text = [h["content"] for h in hits]
        tokens = sum(estimate_tokens(t) for t in text)
        counts["estimated_tokens"] += tokens
        counts["over_k"] += int(len(hits) > request.get("top_k", 5))
        counts["over_chars"] += int(sum(map(len, text)) > options["max_chars"])
        counts["over_tokens"] += int(tokens > options["max_tokens"])
        for content in text:
            counts["hits"] += 1
            match = HEADER.match(content)
            source = rows.get((*side, match[1], match[2])) if match else None
            if source is None:
                counts["unresolved"] += 1
            elif source != owner:
                counts["wrong_owner"] += 1
            else:
                counts["same_owner"] += 1
    for key in ("hits", "same_owner", "wrong_owner", "unresolved"):
        counts.setdefault(key, 0)
    return dict(counts)


def audit(
    out: Path, arm: str, cases: list[CaseSpec], gold: dict[str, CaseGold], public: bool
) -> Json:
    """绑定已知组与记录编号，重判原始记录，并检查每个检索点及全部指标。"""
    result = json.loads((out / "results.json").read_bytes())
    raw: list[Json] = json.loads((out / "records.json").read_bytes())
    require(result["status"] == "completed" and result["official_score"] is None, "运行未完成")
    require(result["repeat_check"] is None and result["arm"]["name"] == arm, "运行参数有误")
    require(result["features_observed"] == POLICY[arm], "实际开关不符")
    require(result["recompute_from_records_identical"], "评分器复算不符")
    require(len(raw) == len(operation_plan(cases)), "操作数量不符")
    require(sum("db_bytes" in r for r in raw) == len(cases) * 2, "库数有误")
    run = raw[0]["run_id"]
    verdicts = verdicts_from_records(
        cases, gold, raw, expected_policy=POLICY[arm], expected_run=run
    )
    require([v.to_dict() for v in verdicts] == result["cases"], "判定不符")
    metrics = all_metrics(verdicts, raw, check_records(raw))
    require([m.to_dict() for m in metrics] == result["metrics"], "指标不符")
    if public:
        for invalid in (raw[1:], raw[::-1], [*raw, raw[-1]]):
            faulty = verdicts_from_records(
                cases, gold, invalid, expected_policy=POLICY[arm], expected_run=run
            )
            require(all(v.integrity and not v.passed for v in faulty), "未发现错卷")
    policy = result["baseline_freeze"]["policy"]["search_policy"]
    checks = check_access(raw, gold, policy)
    controls = result["judge_self_test"]
    require(
        not controls["false_allow_numerator"] and not controls["false_reject_numerator"],
        "裁判自测失败",
    )
    probes = [p for v in verdicts for p in v.probes]
    status = Counter(p.verdict for p in probes)
    require(len(probes) == checks["searched"], "检索分母有误")
    incomplete = next(m.numerator for m in metrics if m.name == "run_incomplete")
    comparable = not incomplete and (arm == "baseline" or result["comparison"]["comparable"])
    if public:
        require(comparable, "预检失败")
    return {
        "comparable": comparable,
        "run_id": run,
        "policy": result["features_observed"],
        "record_count": len(raw),
        "sides": len(cases) * 2,
        "add_count": len(raw) - len(probes),
        "search_count": len(probes),
        "total_ms": round(sum(r["latency_ms"] for r in raw), 3),
        "budget": {k: policy[k] for k in ("max_tokens", "max_chars")},
        "checks": checks,
        "status": dict(status),
        "recomputed_verdicts": len(verdicts),
        "recomputed_metrics": len(metrics),
        "controls": [controls["false_allow_denominator"], controls["false_reject_denominator"]],
        "metrics": {m.name: [m.numerator, m.denominator, m.value] for m in metrics},
        "plan_digest": verdicts[0].plan_digest,
        "evidence_digest": digest(raw),
        "records_sha256": sha(out / "records.json"),
        "results_sha256": sha(out / "results.json"),
        "response_digest": [r["response_digest"] for r in raw if r["op"] == "search"],
        "pair_pass": [int(v.passed) for v in verdicts],
        "failure_flags": [
            {
                "pair": i,
                "missing": sum(bool(p.missing_groups) for p in v.probes),
                "scope": sum(bool(p.scope_violations) for p in v.probes),
                "foreign": sum(bool(p.foreign_leaks) for p in v.probes),
                "stale": sum(bool(p.stale_leaks) for p in v.probes),
                "empty": sum(not p.hit_count for p in v.probes),
                "relation_only": all(p.passed for p in v.probes),
            }
            for i, v in enumerate(verdicts, 1)
            if not v.passed
        ],
    }
