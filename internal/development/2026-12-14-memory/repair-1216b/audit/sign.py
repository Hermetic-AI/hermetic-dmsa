"""先对独立盲推封存，再单独核对出题方答案并签发。"""

from __future__ import annotations

import json
import sys
from collections import Counter
from dataclasses import asdict
from datetime import datetime, timezone

from exercise import exercise, witnesses
from panel import CASES, FRESH, HERE, checked, emit, ensure, raw_rows, sha, texts

from benchmarks.memory_api.spec import CaseGold, CaseSpec, load_gold, match_gold

SEALED = HERE / "blind.jsonl"
RECEIPT = HERE / "seal.json"
REPORT = HERE / "audit.json"


def stamp() -> str:
    """记录本机协调世界时。"""
    return datetime.now(timezone.utc).isoformat()


def provenance() -> dict[str, str]:
    """固定审计依据和脚本字节。"""
    return {path.name: sha(path) for path in (CASES, *sorted(HERE.glob("*.py")))}


def seal() -> None:
    """此阶段只读题面，用独立推断先验证整对可解。"""
    from infer import assess

    initial = provenance()
    cases = checked()
    inferred = assess(cases, raw_rows(CASES))
    checks = exercise(cases, inferred, inferred)
    ensure(initial == provenance(), "blind inputs changed")
    with SEALED.open("x", encoding="utf-8", newline="\n") as handle:
        for case in cases:
            obj = asdict(inferred[case.case_id])
            handle.write(json.dumps(obj, ensure_ascii=False, sort_keys=True) + "\n")
    ensure(load_gold(SEALED) == inferred, "blind serialization")
    emit(
        RECEIPT,
        {
            "official_score": None,
            "stage": "blind_inference",
            "utc": stamp(),
            "sha256": {**initial, SEALED.name: sha(SEALED)},
            "families": dict(Counter(c.family for c in cases)),
            "relations": dict(Counter(c.relation for c in cases)),
            "checks": checks,
        },
    )


def compare(
    cases: list[CaseSpec],
    inferred: dict[str, CaseGold],
    target: dict[str, CaseGold],
) -> dict[str, int]:
    """对比证据原文，不要求短语标注和整条消息字面相同。"""
    match_gold(cases, target)
    diffs: Counter[str] = Counter()
    for case in cases:
        key = case.case_id
        for side in ("left", "right"):
            ours = getattr(inferred[key], side).probes
            theirs = getattr(target[key], side).probes
            for pid, predicted in ours.items():
                actual = theirs[pid]
                rows = texts(getattr(case, side))
                for field in (
                    "allow_empty",
                    "view",
                    "optional",
                    "ambiguity_markers",
                    "history_markers",
                ):
                    if getattr(actual, field) != getattr(predicted, field):
                        diffs[field] += 1
                expected = sorted(sorted(witnesses(rows, g)) for g in predicted.required)
                observed = sorted(sorted(witnesses(rows, g)) for g in actual.required)
                if expected != observed:
                    diffs["required"] += 1
                for token in actual.limit_tokens:
                    if not any(token in g[0] for g in predicted.required):
                        diffs["unsupported_limit"] += 1
                if actual.limit_tokens != predicted.limit_tokens:
                    diffs["encoding_limit"] += 1
                if predicted.required != actual.required:
                    diffs["encoding_required"] += 1
    return dict(diffs)


def verify() -> None:
    """先验封存摘要，再读金标，两份输入都通过才写最终签收。"""
    receipt = json.loads(RECEIPT.read_text(encoding="utf-8"))
    ensure(receipt["sha256"] == {**provenance(), SEALED.name: sha(SEALED)}, "seal mismatch")
    cases = checked()
    predicted = load_gold(SEALED)
    source = FRESH / "gold.jsonl"
    initial = sha(source)
    raw_rows(source)
    truth = load_gold(source)
    differences = compare(cases, predicted, truth)
    checks = exercise(cases, predicted, truth)
    ensure(all(key.startswith("encoding_") for key in differences), str(differences))
    ensure(initial == sha(source), "gold changed")
    ensure(receipt["sha256"] == {**provenance(), SEALED.name: sha(SEALED)}, "inputs changed")
    emit(
        REPORT,
        {
            "official_score": None,
            "stage": "approved",
            "utc": stamp(),
            "sha256": {**receipt["sha256"], RECEIPT.name: sha(RECEIPT), source.name: initial},
            "checks": checks,
            "differences": differences,
        },
    )


if __name__ == "__main__":
    ensure(sys.argv[1:] in (["seal"], ["verify"]), "specify seal or verify")
    if sys.argv[1] == "seal":
        seal()
    else:
        verify()
