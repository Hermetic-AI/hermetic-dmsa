"""仅在调用者提供的临时目录中用原版评分器复验冻结判定。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from benchmarks.memory_api.metrics import compute_metrics, verdicts_from_records
from benchmarks.memory_api.spec import load_cases, load_gold
from benchmarks.memory_api.verdicts import CaseVerdict


def verify(results: Path, prefix: str) -> None:
    """逐题、逐检索点、逐指标复验 V1，禁止丢失记录。"""
    data = Path("benchmarks/memory_api/data")
    cases = load_cases(data / f"{prefix}cases.jsonl")
    gold = load_gold(data / f"{prefix}gold.jsonl")
    records = json.loads((results / "records.json").read_text("utf8"))
    frozen = [
        CaseVerdict.from_dict(json.loads(line))
        for line in (results / "verdicts.jsonl").read_text("utf8").splitlines()
        if line.strip()
    ]
    recomputed = verdicts_from_records(cases, gold, records)
    assert recomputed == frozen, results
    stored = {
        m["name"]: m for m in json.loads((results / "results.json").read_text("utf8"))["metrics"]
    }
    for m in compute_metrics(recomputed, records):
        assert (m.numerator, m.denominator) == (
            stored[m.name]["numerator"],
            stored[m.name]["denominator"],
        )


if __name__ == "__main__":
    verify(Path(sys.argv[1]), "")
    paths = list(Path.cwd().glob("*/records.json"))
    assert len(paths) == 28
    for path in paths:
        name = path.parent.name
        prefix = (
            "confirmation_extra_"
            if name.startswith("confirmation-extra-")
            else "confirmation_"
            if name.startswith("confirmation-")
            else ""
        )
        verify(path.parent, prefix)
