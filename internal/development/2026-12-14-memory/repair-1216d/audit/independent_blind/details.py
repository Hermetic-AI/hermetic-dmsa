"""导出已完成封存与金标比对的全部标注差异，绝不改动封存结果。"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from datetime import datetime, timezone
from typing import Any

from compare_author import COMPARISON, SEAL, normalize
from helpers import need
from inputs import (
    AUTHOR,
    CASES,
    EXPECTED_AUTHOR,
    EXPECTED_CASES,
    EXPECTED_GOLD,
    GOLD,
    OUTPUT,
    frozen_sources,
    sha,
)

from benchmarks.memory_api.judge import judge_probe
from benchmarks.memory_api.spec import ProbeGold, load_cases, load_gold, match_gold

DETAILS = OUTPUT / "author_rule_differences.json"
EXPECTED_COMPARISON = "d4e3e4fcbbf5c9c2c11c032a8e7604999fcdb03472ea57852baa9c6c8bebb1c0"


def impact(
    case_id: str, side: str, pid: str, texts: list[str], own: ProbeGold, author: ProbeGold
) -> dict[str, Any]:
    """对同一组合成回答使用两套判据，保留首个能改变通过与否的反例。"""
    candidates: list[tuple[str, list[str]]] = []
    for rule in (own, author):
        for token in rule.limit_tokens:
            candidates.append(("remove_limit", [text.replace(token, "") for text in texts]))
        terms = [group[0] for group in rule.required] + list(rule.limit_tokens)
        candidates.append(("minimal_terms", list(dict.fromkeys(terms))))
        for value in (*rule.forbidden_current, *rule.forbidden_scoped, *rule.forbidden_foreign):
            candidates.append(("append_current", [*texts, value]))
            candidates.append(("append_historical", [*texts, f"[仅历史]{value}"]))
    diagnostic = None
    for method, rows in candidates:
        hits = [{"content": text} for text in rows if text.strip()]
        first = judge_probe(case_id, side, pid, hits, own)
        second = judge_probe(case_id, side, pid, hits, author)
        example = {
            "method": method,
            "hits": hits,
            "independent": {"verdict": first.verdict, "reasons": first.reasons},
            "author": {"verdict": second.verdict, "reasons": second.reasons},
        }
        if first.passed != second.passed:
            direction = "independent_pass_only" if first.passed else "author_pass_only"
            return {"effect": direction, **example}
        if first.reasons != second.reasons and diagnostic is None:
            diagnostic = example
    need(diagnostic is not None, f"未定位判据差异 {case_id}/{side}/{pid}")
    return {"effect": "diagnostic_difference", **(diagnostic or {})}


def build() -> str:
    """确认输入摘要后，保存所有独立与作者判据差异。"""
    need(sha(COMPARISON) == EXPECTED_COMPARISON, "比对结果摘要不符")
    comparison = json.loads(COMPARISON.read_text(encoding="utf-8"))
    seal = json.loads(SEAL.read_text(encoding="utf-8"))
    need(comparison["comparator_sha256"] == sha(OUTPUT / "compare_author.py"), "比对程序摘要不符")
    need(frozen_sources() == seal["engine_files_sha256"], "通用裁判摘要不符")
    need(comparison["independent_seal_sha256"] == sha(SEAL), "盲核封存摘要不符")
    need(sha(CASES) == EXPECTED_CASES, "题面摘要不符")
    need(sha(GOLD) == EXPECTED_GOLD, "金标摘要不符")
    need(sha(AUTHOR) == EXPECTED_AUTHOR, "作者签名摘要不符")
    cases = load_cases(CASES)
    gold = load_gold(GOLD)
    match_gold(cases, gold)
    inferred = {item["case_id"]: item for item in seal["inferred"]}
    changes: list[dict[str, Any]] = []
    by_family: Counter[str] = Counter()
    by_field: Counter[str] = Counter()
    examples: list[dict[str, Any]] = []
    for case in cases:
        record = inferred[case.case_id]
        author_gold = gold[case.case_id]
        need(record["relation"] == author_gold.relation, "整对关系不一致")
        for side_name, author_side in (("left", author_gold.left), ("right", author_gold.right)):
            sealed_side = record[side_name]["probes"]
            need(set(sealed_side) == set(author_side.probes), "检索点集合不一致")
            for pid, gold_rule in author_side.probes.items():
                own_rule = ProbeGold(**sealed_side[pid])
                own, authored = normalize(own_rule), normalize(gold_rule)
                need(tuple(own_rule.history_markers) == gold_rule.history_markers, "历史标记不一致")
                need(
                    tuple(own_rule.ambiguity_markers) == gold_rule.ambiguity_markers,
                    "歧义标记不一致",
                )
                if own != authored:
                    examples.append(
                        {
                            "case_id": case.case_id,
                            "family": case.family,
                            "side": side_name,
                            "probe_id": pid,
                            "allow_empty": own_rule.allow_empty,
                            **impact(
                                case.case_id,
                                side_name,
                                pid,
                                record["evidence"][side_name][pid],
                                own_rule,
                                gold_rule,
                            ),
                        }
                    )
                for field in own:
                    if own[field] != authored[field]:
                        changes.append(
                            {
                                "case_id": case.case_id,
                                "family": case.family,
                                "side": side_name,
                                "probe_id": pid,
                                "field": field,
                                "independent": own[field],
                                "author": authored[field],
                            }
                        )
                        by_family[f"{case.family}/{field}"] += 1
                        by_field[field] += 1
    need(by_field == comparison["annotation_difference_counts"], "差异分布与首次比较不一致")
    need(len(examples) == comparison["annotation_difference_points"], "差异点数与首次比较不一致")
    payload = {
        "official_score": None,
        "case_sha256": EXPECTED_CASES,
        "gold_sha256": EXPECTED_GOLD,
        "author_record_sha256": EXPECTED_AUTHOR,
        "independent_seal_sha256": sha(SEAL),
        "comparison_sha256": sha(COMPARISON),
        "details_code_sha256": sha(OUTPUT / "details.py"),
        "difference_count": len(changes),
        "difference_point_count": len(
            {(item["case_id"], item["side"], item["probe_id"]) for item in changes}
        ),
        "by_field": dict(sorted(by_field.items())),
        "by_family_and_field": dict(sorted(by_family.items())),
        "differences": changes,
        "synthetic_examples": examples,
        "first_witness_counts": dict(Counter(item["effect"] for item in examples)),
        "impact_scope": (
            "仅使用冻结裁判对比同一模拟回答。每点保留首个改变是否通过的反例；"
            "若只见失败原因改变则记录诊断差异。方向计数不排除另一个方向也会出现。"
            "未运行产品，未签署。"
        ),
        "author_provenance_limit": (
            "作者记录说明金标由会话保留的原始答案恢复，移除前未单独存证 SHA-256。"
            "当前文件摘要、作者签署文件和内容可核对，移除前内容不可独立核验。"
        ),
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
    }
    payload["result_sha256"] = hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, sort_keys=True).encode()
    ).hexdigest()
    with DETAILS.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=2) + "\n")
    return sha(DETAILS)


if __name__ == "__main__":
    build()
