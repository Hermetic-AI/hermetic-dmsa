"""只在独立封存后核对 F 批作者记录与逐字段判据。"""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import fields, replace
from datetime import datetime, timezone
from itertools import combinations
from typing import Any

from checks import as_hits, check_pair
from guard import (
    AUDIT,
    BATCH,
    CASES,
    ENGINE_HASH,
    RUBRIC_HASH,
    checked_cases,
    engine_sources,
    require,
    sha,
    texts,
    unique_keys,
)
from seal import SEAL

from benchmarks.memory_api.judge import judge_probe
from benchmarks.memory_api.spec import (
    CaseGold,
    CaseSpec,
    ProbeGold,
    digest,
    load_gold,
    match_gold,
    parse_case_gold,
)

SEAL_HASH = "54a4f39ef0973b2eb4c634cf3644b160fb2ce145775e8e0d3c5f8599a3758b41"
CASES_HASH = "4a0829b77ea2964e43d562ba4a35b0bf075e6aea135ab45e5216ecaa7e39ca06"
GOLD_HASH = "c6365440cb0d2618e46f90ac0871d9394cf65fe2ad36d47020accd23afe91de9"
AUTHOR_HASH = "4ba43674c24a4a4682736e0e04fc44ebcabdca40ef3f4b7e91e7f66cf8eaf13b"
AUTHOR = BATCH / "fresh" / "author.json"
GOLD = BATCH / "fresh" / "gold.jsonl"
SIGNATURE = AUDIT / "auditor.json"
REVIEWED = {f"f{i:03d}" for i in range(41, 51)}


def verify_seal() -> dict[str, Any]:
    """验封并校验封存程序、判分器和独立推断的全部摘要。"""
    require(sha(SEAL) == SEAL_HASH, "封存文件原始摘要不符")
    data: dict[str, Any] = json.loads(
        SEAL.read_text(encoding="utf-8"), object_pairs_hook=unique_keys
    )
    reference = data.pop("result_sha256")
    require(digest(data) == reference, "封存内容摘要不符")
    require(data["cases_sha256"] == CASES_HASH == sha(CASES), "题面摘要变更")
    require(data["rubric_sha256"] == RUBRIC_HASH, "规范摘要不符")
    require(engine_sources() == data["engine_files_sha256"], "裁判摘要不符")
    require(digest(data["inferred"]) == data["inference_sha256"], "推断内容不符")
    require(data["batch"] == "F" and data["engine_sha256"] == ENGINE_HASH, "封存批次或裁判不符")
    require(
        digest(data["independent_code_sha256"]) == data["independent_code_digest"], "程序摘要不符"
    )
    for name, reference in data["independent_code_sha256"].items():
        require(sha(AUDIT / name) == reference, f"已封存代码改动 {name}")
    return data


def verify_author() -> dict[str, Any]:
    """不读取出题脚本，核对作者记录中的题面、规范与原始答案摘要。"""
    require(sha(AUTHOR) == AUTHOR_HASH, "出题者签署记录变更")
    author: dict[str, Any] = json.loads(
        AUTHOR.read_text(encoding="utf-8"), object_pairs_hook=unique_keys
    )
    require(
        author["status"] == "signed" and author["role"] == "author" and author["batch"] == "F",
        "未签署",
    )
    require(
        author["cases_sha256"] == CASES_HASH and author["rubric_sha256"] == RUBRIC_HASH, "输入不符"
    )
    require(author["gold_sha256"] == GOLD_HASH == sha(GOLD), "作者金标变更")
    for line in GOLD.read_text(encoding="utf-8").splitlines():
        raw = json.loads(line, object_pairs_hook=unique_keys)
        require(set(raw) == {"case_id", "relation", "left", "right"}, "额外整对字段")
        require(all(set(raw[s]) == {"probes"} for s in ("left", "right")), "额外单侧字段")
    return author


def review_withdrawal(case: CaseSpec, original: CaseGold) -> CaseGold:
    """复核已记录的十条撤销动作。只使用题面与封存初解，返回独立副本。"""
    if case.case_id not in REVIEWED:
        return original
    require(case.family == "neighbor_branch", "复核题族错误")
    old, nearby, withdrawn, active = texts(case.right)
    require(texts(case.left) == (old, nearby, withdrawn), "撤销前提不符")
    question = case.right.searches[0]["request"]["query"]
    require(
        (
            "撤销了旧的" in withdrawn
            and "恢复" in active
            and "现改为" in active
            and "不要列撤销记录" in question
        )
        or (
            "withdrew the old" in withdrawn
            and "reinstated" in active
            and "now using" in active
            and "Exclude withdrawal records" in question
        ),
        "第 3 条必须仅撤销旧安排，查询须排除撤销通知",
    )
    initial = original.right.probes["p1"]
    require(
        initial.required == ((active,),)
        and initial.forbidden_current == (old, withdrawn)
        and initial.forbidden_scoped == (nearby,),
        "盲审初解不符",
    )
    revised = replace(initial, forbidden_current=(old,), forbidden_scoped=(nearby, withdrawn))
    return replace(original, right=replace(original.right, probes={"p1": revised}))


def compare() -> dict[str, Any]:
    """先核验两边记录，再逐点逐字段比对，补查超预算原件子集。"""
    data = verify_seal()
    author = verify_author()
    cases, paths = checked_cases(CASES_HASH)
    require(paths == data["single_change_paths"], "单变量检查有变")
    independent = {item["case_id"]: parse_case_gold(item, "sealed") for item in data["inferred"]}
    gold = load_gold(GOLD)
    match_gold(cases, independent)
    match_gold(cases, gold)
    counts: Counter[str] = Counter()
    initial_checks: Counter[str] = Counter()
    raw_differences: list[dict[str, Any]] = []
    extra = 0
    compared = 0
    for case in cases:
        key = case.case_id
        left, right = independent[key], gold[key]
        reviewed = review_withdrawal(case, left)
        require(left.relation == right.relation, f"{key} 关系不符")
        for side, spec in (("left", case.left), ("right", case.right)):
            own = getattr(left, side).probes
            theirs = getattr(right, side).probes
            for probe in spec.searches:
                pid = probe["probe_id"]
                for field in fields(ProbeGold):
                    name = field.name
                    before = getattr(own[pid], name)
                    authored = getattr(theirs[pid], name)
                    if before != authored:
                        raw_differences.append(
                            {
                                "case_id": key,
                                "side": side,
                                "probe_id": pid,
                                "field": name,
                                "sealed": before,
                                "author": authored,
                                "reviewed": getattr(getattr(reviewed, side).probes[pid], name),
                                "resolution": "withdrawal_of_old_entry",
                            }
                        )
                    compared += 1
                originals = texts(spec)
                budget = probe["request"].get("top_k", 5)
                for k in range(budget + 1, len(originals) + 1):
                    for rows in combinations(originals, k):
                        verdict = judge_probe(key, side, pid, as_hits(rows), theirs[pid])
                        require(not verdict.passed, f"{key}/{side}/{pid} 额外交付仍可通过")
                        extra += 1
        require(reviewed == right, f"{key} 复核后仍有未解决差异")
        check_pair(case, left, initial_checks)
        check_pair(case, right, counts)
    require(initial_checks == data["checks"], "原始盲审无法复现")
    require(
        len(raw_differences) == 20
        and {(d["case_id"], d["side"], d["probe_id"], d["field"]) for d in raw_differences}
        == {
            (i, "right", "p1", f)
            for i in REVIEWED
            for f in ("forbidden_scoped", "forbidden_current")
        },
        "初解差异超出已复核的十条撤销动作",
    )
    reconciled = initial_checks.copy()
    reconciled["stale_leaks_rejected"] -= len(REVIEWED)
    reconciled["scope_violations_rejected"] += len(REVIEWED)
    require(counts == reconciled, "金标裁判核对不一致")
    require(counts["all_subsets"] == author["checks"]["subset_checks"], "全组合数量不符")
    require(counts["over_budget_rejected"] == extra, "超预算子集数量不符")
    verify_seal()
    verify_author()
    return {
        "batch": "F",
        "role": "auditor",
        "signer": "/root/blind_audit_f2",
        "status": "signed",
        "signed_utc": datetime.now(timezone.utc).isoformat(),
        "official_score": None,
        "cases_sha256": CASES_HASH,
        "gold_sha256": GOLD_HASH,
        "author_sha256": AUTHOR_HASH,
        "rubric_sha256": RUBRIC_HASH,
        "seal_sha256": SEAL_HASH,
        "inference_sha256": data["inference_sha256"],
        "engine_sha256": ENGINE_HASH,
        "sealed_utc": data["sealed_utc"],
        "independent_code_digest": data["independent_code_digest"],
        "comparator_sha256": sha(AUDIT / "compare.py"),
        "checks": dict(counts),
        "initial_checks": data["checks"],
        "over_budget_subsets_rejected": extra,
        "all_original_subsets": counts["all_subsets"],
        "parsed_fields_compared": compared,
        "initial_matching_fields": compared - len(raw_differences),
        "raw_differences": raw_differences,
        "resolved_differences": len(raw_differences),
        "resolutions": {
            "withdrawal_of_old_entry": {
                "case_ids": sorted(REVIEWED),
                "status": "resolved",
                "rationale": "初解将第 3 条理解为持续停用。复核中英文原件后确认，"
                "第 3 条只撤销第 1 条的旧安排。第 4 条恢复服务并改用新方案，"
                "旧安排依然撤销。题目排除撤销记录，故按预注册规则第 3 条归 forbidden_scoped。"
                "第 1 条仍归 forbidden_current。必要原件、限制和禁项合集均不变。",
            }
        },
        "differences": [],
        "method": "先只读题面独立选择并封存，再核对作者签署与金标摘要。"
        "保留初解和 20 个原始字段差异，逐条核实十条撤销记录后以副本复核。"
        "复核后 120 对的关系、检索点与各标注字段完全相同。"
        "分别复验初解和金标的全部原件子集，不重复计数。未调用产品或正式回放。",
        "scope": data["scope"],
    }


if __name__ == "__main__":
    record = compare()
    with SIGNATURE.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(json.dumps(record, ensure_ascii=False, sort_keys=True, indent=2) + "\n")
