"""06 冻结样本的离线双判。旧版只有首侧的状态，结果仅作回归诊断。"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from zipfile import ZipFile

from benchmarks.memory_api.compare import verdicts_from_records
from benchmarks.memory_api.metrics import compute_metrics
from benchmarks.memory_api.spec import digest, load_cases, load_gold

BASE = Path(__file__).resolve().parents[1]
PACKAGE = BASE / "benchmarks/memory_api"
DELIVERY = PACKAGE / "eval06_delivery"


def test_double_judge(tmp_path: Path) -> None:
    """核对 V1 摘要及判分后，验证 V2 重算可复现。"""
    dual(tmp_path)
    assert (tmp_path / "dual.json").read_bytes() == (DELIVERY / "dual.json").read_bytes()


def dual(out: Path) -> None:
    """以旧版已落盘判定为第一列，对同一批已验证请求与响应重新打分。"""
    meta = json.loads((BASE / "docs/note/1214创新方向/plan-1215/evidence.json").read_text("utf8"))
    checks = json.loads((DELIVERY / "v1.sha256.json").read_text("utf8"))
    rows = []
    with ZipFile(DELIVERY / "v1.zip") as z:
        for name, expected in checks.items():
            assert hashlib.sha256(z.read(name)).hexdigest() == expected
            if name.startswith("benchmarks/memory_api/data/"):
                assert (BASE / name).read_bytes() == z.read(name)
        for run in meta["runs"]:
            folder = run["folder"]
            prefix = {
                "dev": "",
                "confirmation": "confirmation_",
                "confirmation-extra": "confirmation_extra_",
            }[run["suite"]]
            cases = load_cases(PACKAGE / f"data/{prefix}cases.jsonl")
            gold = load_gold(PACKAGE / f"data/{prefix}gold.jsonl")
            records = json.loads(z.read(folder + "/records.json"))
            old = json.loads(z.read(folder + "/results.json"))
            texts = [
                "\n".join(h["content"] for h in r["hits"]) for r in records if r["op"] == "search"
            ]
            assert (
                hashlib.sha256(json.dumps(texts, ensure_ascii=False).encode()).hexdigest()
                == run["texts_sha256"]
            )
            assert old["features_observed"] == run["features"]
            assert sum(v["passed"] for v in old["cases"]) == run["passed"]
            # 补入档案组标识供离线重算，不能将首侧配置当作逐侧实测。
            # Add 是否成功由完整成功回执的摘要核验。
            for r in records:
                r.update(
                    run_id=folder,
                    policy=run["features"],
                    features=old["features_observed"],
                    config_digest=digest(run["features"]),
                )
                if r["op"] == "add":
                    r["success"] = True
            new = verdicts_from_records(
                cases, gold, records, expected_run=folder, expected_policy=run["features"]
            )
            assert not any(v.integrity for v in new), (folder, {v.integrity for v in new})
            comparison = []
            for a, b in zip(old["cases"], new, strict=True):
                assert a["case_id"] == b.case_id
                comparison.append(
                    {
                        "case": b.case_id,
                        "v1": a["passed"],
                        "v2": b.passed,
                        "delta": "tie" if a["passed"] == b.passed else "W" if b.passed else "L",
                        "reasons": b.reasons,
                        "probes": [
                            (p.side, p.probe_id, p.verdict, p.missing_groups) for p in b.probes
                        ],
                    }
                )
            rows.append(
                {
                    "folder": folder,
                    "comparable": False,
                    "official_score": None,
                    "v1": run["passed"],
                    "v2": sum(v.passed for v in new),
                    "total": len(cases),
                    "cases": comparison,
                    "metrics": [m.to_dict() for m in compute_metrics(new, records)],
                }
            )
    (out / "dual.json").write_text(json.dumps(rows, ensure_ascii=False), encoding="utf8")


if __name__ == "__main__":
    import sys

    dual(Path(sys.argv[1]))
