"""只在独立答案封存后使用。比对两份判据并复核正式裁判。"""

from __future__ import annotations

import json
from collections import Counter
from datetime import datetime, timezone
from typing import Any

from checks import CASES, HERE, SEAL, check, inspect_all, sha, sources
from review import exercise, reconcile

from benchmarks.memory_api.judge import judge_case
from benchmarks.memory_api.spec import (
    ProbeGold,
    load_cases,
    load_gold,
    match_gold,
    parse_case_gold,
)


def key(rule: ProbeGold) -> dict[str, Any]:
    """组次序和禁值次序不影响得分，组内第一项影响反事实关系。"""
    return {
        "required": sorted(rule.required),
        "limit_tokens": sorted(rule.limit_tokens),
        "optional": sorted(rule.optional),
        "forbidden_current": sorted(rule.forbidden_current),
        "forbidden_scoped": sorted(rule.forbidden_scoped),
        "forbidden_foreign": sorted(rule.forbidden_foreign),
        "history_markers": sorted(rule.history_markers),
        "ambiguity_markers": sorted(rule.ambiguity_markers),
        "allow_empty": rule.allow_empty,
        "view": rule.view,
    }


def verify(commitment: str, gold_digest: str) -> None:
    """拒绝换题、修改封存结论、改变评分器或未对齐的金标。"""
    check(sha(SEAL) == commitment, "封存摘要不符")
    seal = json.loads(SEAL.read_text(encoding="utf8"))
    check(sha(CASES) == seal["cases_sha256"], "题面摘要不符")
    check(sources() == seal["source_sha256"], "裁判摘要不符")
    for name, checksum in seal["audit_sha256"].items():
        check(sha(HERE / name) == checksum, f"脚本摘要不符 {name}")
    cases = load_cases(CASES)
    inferred = {raw["case_id"]: parse_case_gold(raw, "inference") for raw in seal["answers"]}
    check(inspect_all(cases, inferred) == seal["checks"], "独立推断复算异常")
    reference = CASES.with_name("gold.jsonl")
    check(sha(reference) == gold_digest, "答案摘要不符")
    gold = load_gold(reference)
    match_gold(cases, gold)
    differences: Counter[str] = Counter()
    stats: Counter[str] = Counter()
    for case in cases:
        own, author = inferred[case.case_id], gold[case.case_id]
        results = []
        for name, predicted, expected, side in (
            ("left", own.left, author.left, case.left),
            ("right", own.right, author.right, case.right),
        ):
            hits = {}
            for pid, rule in predicted.probes.items():
                a, b = key(rule), key(expected.probes[pid])
                stats["different_annotation_points"] += int(a != b)
                for field, value in a.items():
                    if value != b[field]:
                        differences[field] += 1
                reconcile(case.family, side, pid, rule, expected.probes[pid])
                hits[pid] = exercise(
                    case.case_id, name, pid, side, rule, expected.probes[pid], stats
                )
            results.append(hits)
        check(judge_case(case, author, results[0], results[1]).passed, case.case_id)
        stats["pairs"] += 1
    check(sha(reference) == gold_digest, "答案发生变化")
    check(sha(CASES) == seal["cases_sha256"], "题面发生变化")
    summary = {
        "official_score": None,
        "cases_sha256": seal["cases_sha256"],
        "gold_sha256": gold_digest,
        "inference_sha256": commitment,
        "verification_sha256": sha(HERE / "verify.py"),
        "source_sha256": sources(),
        "review_sha256": sha(HERE / "review.py"),
        "annotation_differences": differences,
        "unresolved": 0,
        "checks": stats,
        "sealed_at_utc": seal["sealed_at_utc"],
        "verified_at_utc": datetime.now(timezone.utc).isoformat(),
    }
    with (HERE / "verification.json").open("x", encoding="utf8", newline="\n") as target:
        target.write(json.dumps(summary, ensure_ascii=False, indent=2) + "\n")
