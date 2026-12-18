"""复核最终归档并导出可筛选的逐题变化和按族配对结果。"""

from __future__ import annotations

import csv
import hashlib
import json
import statistics
import sys
from pathlib import Path
from typing import Any
from zipfile import ZipFile

from benchmarks.memory_api.arms import resolve_arm
from benchmarks.memory_api.compare import compare_runs, verdicts_from_records
from benchmarks.memory_api.metrics import compute_metrics
from benchmarks.memory_api.spec import load_cases, load_gold

BASE = Path(__file__).resolve().parents[1]
PACKAGE = BASE / "benchmarks/memory_api"
DELIVERY = PACKAGE / "eval06_delivery"


def delta(first: bool | None, second: bool) -> str:
    """对照在前，候选在后。"""
    if first is None:
        return "NA"
    return "tie" if first == second else "W" if second else "L"


def summarize(out: Path, archive: Path) -> None:
    """检查归档与复算完全相符，再导出诊断表。"""
    dual = {r["folder"]: r for r in json.loads((DELIVERY / "dual.json").read_text("utf8"))}
    details = []
    summary = []
    families = []
    baselines: dict[str, Any] = {}
    with ZipFile(archive) as z:
        hashes = json.loads(z.read("snapshot.json"))
        for file, h in hashes.items():
            if file.startswith("benchmarks/"):
                assert hashlib.sha256((BASE / file).read_bytes()).hexdigest() == h, file
        for file in z.namelist():
            if not file.endswith("/results.json"):
                continue
            folder = file.split("/")[0]
            payload = json.loads(z.read(file))
            records = json.loads(z.read(folder + "/records.json"))
            arm = payload["arm"]["name"]
            suite = "v2" if folder.startswith("v2-") else payload["suite"]
            prefix = {
                "dev": "",
                "confirmation": "confirmation_",
                "confirmation-extra": "confirmation_extra_",
                "v2": "dev_",
            }[suite]
            data = DELIVERY / "v2" if suite == "v2" else PACKAGE / "data"
            cases = load_cases(data / f"{prefix}cases.jsonl")
            gold = load_gold(data / f"{prefix}gold.jsonl")
            expected = {
                k.removeprefix("DMSA_FEATURE_").lower(): int(v)
                for k, v in resolve_arm(arm).env().items()
            }
            group = verdicts_from_records(cases, gold, records, expected_policy=expected)
            assert all(not v.integrity for v in group)
            assert [v.to_dict() for v in group] == payload["cases"], folder
            metrics = {m.name: m for m in compute_metrics(group, records)}
            assert all(m.to_dict() in payload["metrics"] for m in metrics.values())
            assert payload["official_score"] is None
            if arm == "baseline":
                baselines[suite] = (group, records)
            base, base_records = baselines[suite]
            comp = compare_runs(base, group, base_records, records)
            assert comp["comparable"], folder
            prev = {x["case"]: x for x in dual.get(folder, {}).get("cases", [])}
            rates = []
            for family in sorted({c.family for c in cases}):
                ids = [i for i, c in enumerate(cases) if c.family == family]
                passed = sum(group[i].passed for i in ids)
                rates.append(passed / len(ids))
                changes = [comp["per_case"][cases[i].case_id] for i in ids]
                families.append(
                    [folder, family, passed, len(ids), changes.count("W"), changes.count("L")]
                )
            for c, v in zip(cases, group, strict=True):
                old = prev.get(c.case_id, {})
                details.append(
                    [
                        folder,
                        c.family,
                        c.case_id,
                        old.get("v1"),
                        old.get("v2"),
                        old.get("delta", "NA"),
                        v.passed,
                        delta(old.get("v2"), v.passed),
                        comp["per_case"][c.case_id],
                        " | ".join(v.reasons),
                        " | ".join(
                            f"{p.side}/{p.probe_id} {p.verdict} {' '.join(p.reasons)}"
                            for p in v.probes
                            if not p.passed
                        ),
                    ]
                )
            summary.append(
                [
                    folder,
                    dual.get(folder, {}).get("v1"),
                    dual.get(folder, {}).get("v2"),
                    sum(v.passed for v in group),
                    len(group),
                    statistics.mean(rates),
                    comp["fixed"],
                    comp["broken"],
                    len(records),
                    sum(r["latency_ms"] for r in records),
                    metrics["context_chars_per_search"].numerator,
                    metrics["db_bytes_per_side"].numerator,
                    metrics["search_latency_p95_ms"].value,
                    *[
                        f"{m.numerator}/{m.denominator}"
                        for m in (
                            metrics[k]
                            for k in (
                                "first_hit_valid_rate",
                                "stale_leak_rate",
                                "required_evidence_coverage",
                                "required_complete_rate",
                                "error_rate",
                                "pending_rate",
                                "missing_rate",
                            )
                        )
                    ],
                ]
            )
    assert len(summary) == 36
    for name, header, rows in [
        (
            "summary",
            "run V1_old V2_old V2_new n family_macro W L requests elapsed_ms "
            "chars db_bytes p95_ms first stale coverage complete errors pending missing",
            summary,
        ),
        (
            "cases",
            "run family case V1_old V2_old judge_delta V2_new "
            "snapshot_delta vs_off relation failed_probes",
            details,
        ),
        ("families", "run family passed n W L", families),
    ]:
        with (out / f"{name}.csv").open("w", encoding="utf-8-sig", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(header.split())
            writer.writerows(rows)


def test_matrix_archive(tmp_path: Path) -> None:
    """每条落盘请求与判分、指标均可复算。"""
    summarize(tmp_path, DELIVERY / "accepted/matrix.zip")
    for name in ("summary", "cases", "families"):
        assert (tmp_path / f"{name}.csv").read_bytes() == (DELIVERY / f"{name}.csv").read_bytes()


if __name__ == "__main__":
    summarize(Path(sys.argv[1]), Path(sys.argv[2]))
