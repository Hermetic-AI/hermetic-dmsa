"""先核实题面，再将只由题面推导的结论一次性写入盲审目录。"""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import asdict
from datetime import datetime, timezone

from checks import CASES, HERE, SEAL, check, inspect_all, sha, sources
from infer import infer_pair

from benchmarks.memory_api.spec import CaseGold, digest, load_cases


def freeze(expected: str) -> None:
    """保留题面、推断逻辑和判分依赖的字节摘要以及逐题独立判断。"""
    check(sha(CASES) == expected, "题面摘要不符")
    cases = load_cases(CASES)
    identities = {digest([asdict(case.left), asdict(case.right)]) for case in cases}
    check(len(identities) == len(cases), "完全相同的题面")
    answers: dict[str, CaseGold] = {}
    controls: dict[str, str] = {}
    for case in cases:
        answer, control = infer_pair(case)
        answers[case.case_id] = answer
        controls[case.case_id] = control

    snapshot = {
        "official_score": None,
        "cases_sha256": expected,
        "source_sha256": sources(),
        "audit_sha256": {name: sha(HERE / name) for name in ("checks.py", "infer.py", "seal.py")},
        "families": Counter(case.family for case in cases),
        "controls": controls,
        "checks": inspect_all(cases, answers),
        "answers": [asdict(answer) for answer in answers.values()],
        "sealed_at_utc": datetime.now(timezone.utc).isoformat(),
    }
    check(sha(CASES) == expected, "题面发生变化")
    with SEAL.open("x", encoding="utf8", newline="\n") as target:
        target.write(json.dumps(snapshot, ensure_ascii=False, sort_keys=True) + "\n")
