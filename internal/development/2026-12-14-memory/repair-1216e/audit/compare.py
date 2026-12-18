"""只在独立封存后核对 E 批作者记录与逐字段判据。"""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import fields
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
    ProbeGold,
    digest,
    load_gold,
    match_gold,
    parse_case_gold,
)

SEAL_HASH = "f8a5454d20cf5acf358d53aa2a6edffdaa2a1f269f5ca34d931f4531995a2ae5"
CASES_HASH = "ae5d7e3592fc8538e837ac31e3e9f63803b305137b63e7517d093cecbf665175"
GOLD_HASH = "f73f52cf53b4a8ebb89b1db75ce1a205d36085f01cec33a4a86a5a3cf260b22c"
AUTHOR_HASH = "ef038bbd341f2f252f7192ebca3f786aeb43647e6f75b711423698de7bfd2af4"
AUTHOR = BATCH / "fresh" / "author.json"
GOLD = BATCH / "fresh" / "gold.jsonl"
SIGNATURE = AUDIT / "auditor.json"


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
        author["status"] == "signed" and author["role"] == "author" and author["batch"] == "E",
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
    extra = 0
    compared = 0
    for case in cases:
        key = case.case_id
        left, right = independent[key], gold[key]
        require(left.relation == right.relation, f"{key} 关系不符")
        for side, spec in (("left", case.left), ("right", case.right)):
            own = getattr(left, side).probes
            theirs = getattr(right, side).probes
            for probe in spec.searches:
                pid = probe["probe_id"]
                for field in fields(ProbeGold):
                    name = field.name
                    require(
                        getattr(own[pid], name) == getattr(theirs[pid], name),
                        f"{key}/{side}/{pid} 差异 {name}",
                    )
                    compared += 1
                originals = texts(spec)
                budget = probe["request"].get("top_k", 5)
                for k in range(budget + 1, len(originals) + 1):
                    for rows in combinations(originals, k):
                        verdict = judge_probe(key, side, pid, as_hits(rows), theirs[pid])
                        require(not verdict.passed, f"{key}/{side}/{pid} 额外交付仍可通过")
                        extra += 1
        require(left == right, f"{key} 解析后不相等")
        check_pair(case, right, counts)
    require(counts == data["checks"], "金标裁判核对不一致")
    require(counts["all_subsets"] + extra == author["checks"]["subset_checks"], "全组合数量不符")
    verify_seal()
    verify_author()
    return {
        "batch": "E",
        "role": "auditor",
        "signer": "/root/verify_audit",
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
        "comparator_sha256": sha(AUDIT / "compare.py"),
        "checks": data["checks"],
        "over_budget_subsets_rejected": extra,
        "all_original_subsets": counts["all_subsets"] + extra,
        "parsed_fields_compared": compared,
        "differences": [],
        "method": "先只读题面独立选择并封存，再核对作者签署与金标摘要。"
        "冻结解析器下 120 对的关系、检索点与每个标注字段全部相同，包含原件、限制和禁止项顺序。"
        "封存时枚举预算内子集，签署前补查全部超预算子集。未调用产品或正式回放。",
        "scope": data["scope"],
    }


if __name__ == "__main__":
    record = compare()
    with SIGNATURE.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(json.dumps(record, ensure_ascii=False, sort_keys=True, indent=2) + "\n")
