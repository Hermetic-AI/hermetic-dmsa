"""不接触金标的 D 轮独立推断、裁判复核与只写一次的摘要封存。"""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import asdict
from datetime import datetime, timezone

from decisions import infer_case
from inputs import (
    AUTHOR,
    CASES,
    EXPECTED_AUTHOR,
    EXPECTED_CASES,
    OUTPUT,
    frozen_sources,
    read_cases,
    require,
    sha,
)
from validate import validate_case

from benchmarks.memory_api.spec import digest

SEAL = OUTPUT / "independent_seal.json"


def freeze() -> str:
    """推导 120 对答案后保存输入、代码、裁判和结果摘要。"""
    cases = read_cases()
    sources = frozen_sources()
    require(sha(AUTHOR) == EXPECTED_AUTHOR, "作者签名记录摘要不符")
    records = []
    all_answers = []
    totals: Counter[str] = Counter()
    for case in cases:
        answer, evidence, basis = infer_case(case)
        record, counters = validate_case(case, answer, evidence)
        totals.update(counters)
        records.append(record)
        all_answers.append(
            {
                "case_id": case.case_id,
                "relation": answer.relation,
                "left": asdict(answer.left),
                "right": asdict(answer.right),
                "evidence": evidence,
                "basis": basis,
            }
        )
    code_names = (
        "inputs.py",
        "helpers.py",
        "families_temporal.py",
        "families_scope.py",
        "families_entities.py",
        "decisions.py",
        "validate.py",
        "freeze.py",
    )
    code = {name: sha(OUTPUT / name) for name in code_names}
    payload = {
        "official_score": None,
        "case_sha256": EXPECTED_CASES,
        "author_record_sha256": EXPECTED_AUTHOR,
        "frozen_engine_sha256": digest(sources),
        "engine_files_sha256": sources,
        "independent_code_sha256": code,
        "independent_code_digest": digest(code),
        "interpretation": "仅依据 cases.jsonl 独立推导；未解析 gold.jsonl 内容",
        "case_count": len(cases),
        "families": dict(sorted(Counter(case.family for case in cases).items())),
        "checks": dict(sorted(totals.items())),
        "inferred": all_answers,
        "judge_results": records,
        "sealed_at_utc": datetime.now(timezone.utc).isoformat(),
    }
    payload["result_sha256"] = digest(payload)
    require(sha(CASES) == EXPECTED_CASES, "封存前题面摘要改变")
    require(frozen_sources() == sources, "封存时裁判源码改变")
    with SEAL.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(json.dumps(payload, ensure_ascii=False, sort_keys=True) + "\n")
    return sha(SEAL)


if __name__ == "__main__":
    print(freeze())
