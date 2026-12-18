"""仅在作者交付金标前写入 D 批独立推断及其原文证据摘要。"""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import asdict
from datetime import datetime, timezone
from typing import Any

from checks import CASES, HERE, SEAL, check, control, inputs, language, sha, sources
from exercise import Sources, exercise
from infer import infer

from benchmarks.memory_api.spec import CaseGold, ProbeGold, SideGold


def freeze(expected: str) -> None:
    """按原始请求逐项推断，记录单变量对照和原文行。"""
    cases = inputs(expected)
    controls: dict[str, str] = {}
    evidence: Sources = {}
    inferred: dict[str, CaseGold] = {}
    for case in cases:
        cid = case.case_id
        controls[cid] = control(case)
        evidence[cid] = {}
        sides: list[SideGold] = []
        for name, side in (("left", case.left), ("right", case.right)):
            evidence[cid][name] = {}
            probes: dict[str, ProbeGold] = {}
            for request in side.searches:
                pid = request["probe_id"]
                rule, rows = infer(case, side, request["request"])
                probes[pid] = rule
                evidence[cid][name][pid] = rows
            sides.append(SideGold(probes))
        inferred[cid] = CaseGold(cid, case.relation, sides[0], sides[1])
    snapshot: dict[str, Any] = {
        "official_score": None,
        "cases_sha256": expected,
        "source_sha256": sources(),
        "audit_sha256": {
            name: sha(HERE / name) for name in ("checks.py", "exercise.py", "infer.py", "seal.py")
        },
        "families": Counter(case.family for case in cases),
        "languages": Counter(language(case) for case in cases),
        "controls": controls,
        "answers": [asdict(item) for item in inferred.values()],
        "evidence": evidence,
        "checks": exercise(cases, inferred, evidence),
        "sealed_at_utc": datetime.now(timezone.utc).isoformat(),
    }
    check(sha(CASES) == expected, "题面发生变化")
    with SEAL.open("x", encoding="utf8", newline="\n") as target:
        target.write(json.dumps(snapshot, ensure_ascii=False, sort_keys=True) + "\n")
