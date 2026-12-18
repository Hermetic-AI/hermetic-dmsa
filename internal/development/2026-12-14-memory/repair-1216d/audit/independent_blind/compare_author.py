"""封存后与作者金标比较，只读输入并写独立比较结果。"""

from __future__ import annotations

import json
from collections import Counter
from datetime import datetime, timezone
from typing import Any

from benchmarks.memory_api.judge import judge_case, judge_probe
from benchmarks.memory_api.spec import ProbeGold, load_cases, load_gold, match_gold

from helpers import need
from inputs import (
    AUTHOR,
    CASES,
    GOLD,
    EXPECTED_AUTHOR,
    EXPECTED_CASES,
    EXPECTED_GOLD,
    OUTPUT,
    frozen_sources,
    sha,
)

SEAL = OUTPUT / "independent_seal.json"
COMPARISON = OUTPUT / "author_comparison.json"


def normalize(rule: ProbeGold) -> dict[str, Any]:
    """规范化顺序以发现实际标注差异。"""
    return {
        "required": sorted(tuple(sorted(group)) for group in rule.required),
        "optional": sorted(tuple(sorted(group)) for group in rule.optional),
        "limit_tokens": sorted(rule.limit_tokens),
        "forbidden_current": sorted(rule.forbidden_current),
        "forbidden_scoped": sorted(rule.forbidden_scoped),
        "forbidden_foreign": sorted(rule.forbidden_foreign),
        "allow_empty": rule.allow_empty,
        "view": rule.view,
    }


def remove_terms(text: str, terms: tuple[str, ...]) -> str:
    """在合成删除测试中移除一个必要组中的所有标记。"""
    for term in terms:
        text = text.replace(term, "")
    return text


def compare() -> str:
    """核实输入签名后，用金标裁判复核已封存证据。"""
    need(
        sha(SEAL) == "46ef063e4bc1185f39cdeff31c3ec5d7fadce30ad90f648d935bc9decbfddd19",
        "盲核摘要改变",
    )
    seal = json.loads(SEAL.read_text(encoding="utf-8"))
    need(sha(CASES) == EXPECTED_CASES == seal["case_sha256"], "题面摘要不符")
    need(sha(GOLD) == EXPECTED_GOLD, "金标摘要不符")
    need(sha(AUTHOR) == EXPECTED_AUTHOR == seal["author_record_sha256"], "作者签名摘要不符")
    source_hashes = frozen_sources()
    need(source_hashes == seal["engine_files_sha256"], "冻结裁判源码不符")
    for name, checksum in seal["independent_code_sha256"].items():
        need(sha(OUTPUT / name) == checksum, f"盲核程序摘要不符：{name}")

    cases = load_cases(CASES)
    gold = load_gold(GOLD)
    match_gold(cases, gold)
    independent = {item["case_id"]: item for item in seal["inferred"]}
    diff_counts: Counter[str] = Counter()
    checks: Counter[str] = Counter()
    relation_failures: list[str] = []
    point_failures: list[dict[str, str]] = []
    annotation_differences: list[dict[str, Any]] = []

    for case in cases:
        sealed = independent[case.case_id]
        expected = gold[case.case_id]
        raw_evidence = sealed["evidence"]
        maps: list[dict[str, list[dict[str, str]]]] = []
        for side_name, side, sealed_side, gold_side in (
            ("left", case.left, sealed["left"], expected.left),
            ("right", case.right, sealed["right"], expected.right),
        ):
            hits: dict[str, list[dict[str, str]]] = {}
            for search in side.searches:
                pid = search["probe_id"]
                predicted = ProbeGold(**sealed_side["probes"][pid])
                target = gold_side.probes[pid]
                predicted_rule = normalize(predicted)
                target_rule = normalize(target)
                for field in predicted_rule:
                    if predicted_rule[field] != target_rule[field]:
                        diff_counts[field] += 1
                        annotation_differences.append(
                            {
                                "point": f"{case.case_id}/{side_name}/{pid}",
                                "field": field,
                                "independent": predicted_rule[field],
                                "author": target_rule[field],
                            }
                        )
                texts = raw_evidence[side_name][pid]
                hits[pid] = [{"content": text} for text in texts]
                verdict = judge_probe(case.case_id, side_name, pid, hits[pid], target)
                checks["gold_probe_tests"] += 1
                checks["gold_probe_passed"] += int(verdict.passed)
                if not verdict.passed:
                    point_failures.append(
                        {
                            "point": f"{case.case_id}/{side_name}/{pid}",
                            "reason": "; ".join(verdict.reasons),
                        }
                    )
                for group in target.required:
                    mutilated = [{"content": remove_terms(text, group)} for text in texts]
                    missing = judge_probe(case.case_id, side_name, pid, mutilated, target)
                    checks["gold_required_group_tests"] += 1
                    checks["gold_required_group_rejected"] += int(not missing.passed)
                    if missing.passed:
                        point_failures.append(
                            {
                                "point": f"{case.case_id}/{side_name}/{pid}",
                                "reason": "删除必需组后仍通过",
                            }
                        )
                for token in target.limit_tokens:
                    mutilated = [{"content": text.replace(token, "")} for text in texts]
                    missing_limit = judge_probe(case.case_id, side_name, pid, mutilated, target)
                    checks["gold_limit_tests"] += 1
                    checks["gold_limit_rejected"] += int(not missing_limit.passed)
                    if missing_limit.passed:
                        point_failures.append(
                            {
                                "point": f"{case.case_id}/{side_name}/{pid}",
                                "reason": f"删除限制语后仍通过：{token}",
                            }
                        )
                for field, terms in (
                    ("stale", target.forbidden_current),
                    ("scope", target.forbidden_scoped),
                    ("foreign", target.forbidden_foreign),
                ):
                    for term in terms:
                        contaminated = judge_probe(
                            case.case_id,
                            side_name,
                            pid,
                            [*hits[pid], {"content": term}],
                            target,
                        )
                        captured = (
                            contaminated.stale_leaks
                            if field == "stale"
                            else contaminated.scope_violations
                            if field == "scope"
                            else contaminated.foreign_leaks
                        )
                        checks[f"gold_{field}_tests"] += 1
                        checks[f"gold_{field}_rejected"] += int(
                            not contaminated.passed and term in captured
                        )
            maps.append(hits)
        relation = judge_case(case, expected, maps[0], maps[1])
        checks["gold_pair_tests"] += 1
        checks["gold_pair_passed"] += int(relation.passed)
        if not relation.passed:
            relation_failures.append(case.case_id)

    author = json.loads(AUTHOR.read_text(encoding="utf-8"))
    result: dict[str, Any] = {
        "official_score": None,
        "case_sha256": EXPECTED_CASES,
        "gold_sha256": EXPECTED_GOLD,
        "author_record_sha256": EXPECTED_AUTHOR,
        "independent_seal_sha256": sha(SEAL),
        "comparator_sha256": sha(OUTPUT / "compare_author.py"),
        "frozen_engine_sha256": seal["frozen_engine_sha256"],
        "case_count": len(cases),
        "author_signs_input_digest": author.get("cases_sha256") == EXPECTED_CASES,
        "annotation_difference_counts": dict(sorted(diff_counts.items())),
        "annotation_difference_points": len({item["point"] for item in annotation_differences}),
        "annotation_differences_sample": annotation_differences[:50],
        "checks": dict(sorted(checks.items())),
        "gold_probe_failures": point_failures,
        "gold_pair_failures": relation_failures,
        "independent_signable": not (annotation_differences or point_failures or relation_failures),
        "sealed_at_utc": seal["sealed_at_utc"],
        "compared_at_utc": datetime.now(timezone.utc).isoformat(),
    }
    result["comparison_sha256"] = (
        __import__("hashlib")
        .sha256(json.dumps(result, ensure_ascii=False, sort_keys=True).encode())
        .hexdigest()
    )
    need(sha(CASES) == EXPECTED_CASES and sha(GOLD) == EXPECTED_GOLD, "比对期间输入摘要改变")
    with COMPARISON.open("x", encoding="utf-8", newline="\n") as output:
        output.write(json.dumps(result, ensure_ascii=False, sort_keys=True, indent=2) + "\n")
    return sha(COMPARISON)


if __name__ == "__main__":
    print(compare())
