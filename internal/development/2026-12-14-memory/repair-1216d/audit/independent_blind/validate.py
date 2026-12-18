"""使用冻结逐点裁判检查独立答案、必要组、禁值和整对关系。"""

from __future__ import annotations

from collections import Counter
from typing import Any

from helpers import need

from benchmarks.memory_api.gold_models import CaseGold, ProbeGold
from benchmarks.memory_api.judge import judge_case, judge_probe
from benchmarks.memory_api.spec import CaseSpec, digest


def check_probe(
    case: CaseSpec,
    side_name: str,
    probe_id: str,
    source_texts: list[str],
    rule: ProbeGold,
) -> tuple[dict[str, Any], Counter[str]]:
    """回放原文给冻结裁判，再逐项检验删组和夹带禁值。"""
    hits = [{"content": text} for text in source_texts]
    result = judge_probe(case.case_id, side_name, probe_id, hits, rule)
    counters: Counter[str] = Counter()
    counters["probes"] += 1
    counters[f"view_{rule.view}"] += 1
    counters["empty_allowed_rules"] += int(rule.allow_empty)
    counters["nonempty_answers"] += int(bool(source_texts))
    counters["required_groups"] += len(rule.required)
    for group in rule.required:
        removed = [{"content": _remove_terms(text, group)} for text in source_texts]
        if not group:
            continue
        verdict = judge_probe(case.case_id, side_name, probe_id, removed, rule)
        counters["required_group_rejections"] += int(not verdict.passed)
        counters["overlapping_required_groups"] += int(len(verdict.missing_groups) > 1)
    for attribute, terms in (
        ("forbidden_current", rule.forbidden_current),
        ("forbidden_scoped", rule.forbidden_scoped),
        ("forbidden_foreign", rule.forbidden_foreign),
    ):
        for term in terms:
            verdict = judge_probe(
                case.case_id, side_name, probe_id, [*hits, {"content": term}], rule
            )
            captured = (
                verdict.stale_leaks
                if attribute == "forbidden_current"
                else verdict.scope_violations
                if attribute == "forbidden_scoped"
                else verdict.foreign_leaks
            )
            counters["banned_value_tests"] += 1
            counters["banned_value_rejected"] += int(not verdict.passed and term in captured)
    return result.to_dict(), counters


def _remove_terms(text: str, group: tuple[str, ...]) -> str:
    """移除一组全部同义答案词，验证该必要组不可缺失。"""
    for term in group:
        text = text.replace(term, "")
    return text


def validate_case(
    case: CaseSpec,
    gold: CaseGold,
    evidence: dict[str, dict[str, list[str]]],
) -> tuple[dict[str, Any], Counter[str]]:
    """复核左右所有检索点和冻结关系判定。"""
    side_hits: list[dict[str, list[dict[str, str]]]] = []
    points: dict[str, Any] = {}
    totals: Counter[str] = Counter()
    for name, side, side_gold in (
        ("left", case.left, gold.left),
        ("right", case.right, gold.right),
    ):
        hits_by_probe: dict[str, list[dict[str, str]]] = {}
        docs = [str(message["content"]) for add in side.adds for message in add["messages"]]
        for search in side.searches:
            pid = search["probe_id"]
            texts = evidence[name][pid]
            need(
                len(texts) <= search["request"].get("top_k", 5),
                f"{case.case_id}/{name}/{pid} top_k",
            )
            need(all(text in docs for text in texts), f"{case.case_id}/{name}/{pid} 原文来源")
            annotation = side_gold.probes[pid]
            verdict, counters = check_probe(case, name, pid, texts, annotation)
            totals.update(counters)
            hits_by_probe[pid] = [{"content": text} for text in texts]
            points[f"{name}/{pid}"] = {
                "request": search["request"],
                "source_texts": texts,
                "annotation": {
                    "required": annotation.required,
                    "limit_tokens": annotation.limit_tokens,
                    "forbidden_current": annotation.forbidden_current,
                    "forbidden_scoped": annotation.forbidden_scoped,
                    "forbidden_foreign": annotation.forbidden_foreign,
                    "allow_empty": annotation.allow_empty,
                    "view": annotation.view,
                },
                "judge": verdict,
            }
        side_hits.append(hits_by_probe)
    relation = judge_case(case, gold, side_hits[0], side_hits[1])
    totals["pairs"] += 1
    totals["relation_passed"] += int(relation.passed)
    return {
        "case_id": case.case_id,
        "family": case.family,
        "expected_relation": case.relation,
        "relation_passed": relation.passed,
        "relation_reasons": relation.reasons,
        "points": points,
        "relation_digest": digest(relation.to_dict()),
    }, totals
