"""M5 06 已见题审计。只读 M4 开工与最终的 V2 dev 记录。"""

from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path
from typing import Any

from formal_grid import simulate

from benchmarks.memory_api.arms import resolve_arm
from benchmarks.memory_api.cli_run import all_metrics
from benchmarks.memory_api.compare import compare_runs, verdicts_from_records
from benchmarks.memory_api.spec import (
    CaseGold,
    CaseSpec,
    digest,
    load_cases,
    load_gold,
    match_gold,
    operation_plan,
)
from benchmarks.memory_api.verbatim import check_records
from benchmarks.memory_api.verdicts import CaseVerdict
from dmsa.errors import DMSAError

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[5]
DATA = Path("benchmarks/memory_api/eval06_delivery/v2")
REF = HERE.parents[1] / "m4-comparison.json"
TARGET = "cf-sets-budget"
ARMS = ("baseline", "only_01", "only_05", "core_01_05", "core_02", "core_03", "core_04", "full")
KEYS = ("scope_revision", "recheck", "evidence_sets", "source_span", "support_state")
Row = dict[str, Any]


def sha(path: Path) -> str:
    """计算文件字节摘要。"""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def inputs(root: Path) -> dict[str, str]:
    """只读取 M4 两版清单里的代码、配置、公开题和指定开发记录。"""
    ref = json.loads(REF.read_bytes())
    watched = [HERE / "formal_grid.py", REF, HERE / "audit.py", HERE / "budget_b1.py"]
    for index, base in ((0, root), (2, root / "verified")):
        manifest = base / "snapshot.json"
        assert sha(manifest) == ref["snapshot_sha256"][index]
        watched.append(manifest)
        files = json.loads(manifest.read_bytes())
        assert len(files) == ref["snapshot_files"][index]
        for name, expected in files.items():
            if not (
                name.endswith(".py")
                or name == "pyproject.toml"
                or name in {(DATA / f"dev_{key}.jsonl").as_posix() for key in ("gold", "cases")}
            ):
                continue
            path = base / name
            assert sha(path) == expected, name
            watched.append(path)
            if name.startswith("benchmarks/"):
                assert sha(ROOT / name) == expected, name
                watched.append(ROOT / name)
        for arm in ARMS:
            watched.extend(
                base / f"v2-{arm}" / f
                for f in ("records.json", "records.jsonl", "results.json", "verdicts.jsonl")
            )
    return {str(p): sha(p) for p in sorted(set(watched))}


def corrupt(
    cases: list[CaseSpec],
    gold: dict[str, CaseGold],
    rows: list[Row],
    policy: dict[str, int],
    run: str,
) -> list[str]:
    """仅对内存副本注入损坏，检查完整性和比较门禁。"""
    i = next(i for i, r in enumerate(rows) if r["case_id"] == TARGET)
    j = i + 3
    assert rows[j]["op"] == "search"
    good = verdicts_from_records(cases, gold, rows, expected_policy=policy, expected_run=run)
    damaged = {
        "缺Add": rows[:i] + rows[i + 1 :],
        "重复Add": rows[:i] + rows[i : i + 1] + rows[i:],
        "倒序": list(reversed(rows)),
        "缺左侧": rows[:i] + rows[i + 4 :],
        "只留右查": [rows[i + 7]],
    }
    for label, pos, key, value in [
        ("失败Add", i, "success", False),
        ("错配置", j, "features", {}),
        ("错侧", j, "side", "right"),
        ("混运行", j, "run_id", "mix"),
        ("错请求", j, "request_digest", "bad"),
        ("HTTP错误", j, "status_code", 500),
        ("响应摘要", j, "response_digest", "bad"),
    ]:
        damaged[label] = [*rows[:pos], {**rows[pos], key: value}, *rows[pos + 1 :]]
    for label, bad in damaged.items():
        vs = verdicts_from_records(cases, gold, bad, expected_policy=policy, expected_run=run)
        v = next(x for x in vs if x.case_id == TARGET)
        assert v.integrity, label
        assert not v.passed, label
        assert not compare_runs(good, vs, rows, bad)["comparable"], label
    return list(damaged)


def replay(root: Path) -> list[Row]:
    """重算两版各八组公开开发集，拒绝以丢失记录或错配配置比较。"""
    refs = {r["arm"]: r for r in json.loads(REF.read_bytes())["runs"] if r["suite"] == "v2"}
    cases = load_cases(ROOT / DATA / "dev_cases.jsonl")
    gold = load_gold(ROOT / DATA / "dev_gold.jsonl")
    match_gold(cases, gold)
    assert len(cases) == 25
    output = []
    seen = set()
    for index, base in ((0, root), (2, root / "verified")):
        baseline: list[CaseVerdict] = []
        base_rows: list[Row] = []
        for arm in ARMS:
            path = base / f"v2-{arm}"
            result = json.loads((path / "results.json").read_bytes())
            rows = json.loads((path / "records.json").read_bytes())
            for name, expected in (("records", rows), ("verdicts", result["cases"])):
                assert [
                    json.loads(s) for s in (path / f"{name}.jsonl").read_bytes().splitlines()
                ] == expected
            ref = refs[arm]
            policy = dict(zip(KEYS, ref["switches_01_02_03_04_05"], strict=True))
            assert result["features_observed"] == policy
            assert result["arm"]["name"] == arm
            assert result["arm"]["feature_env"] == resolve_arm(arm).env()
            assert result["official_score"] is None
            assert result["status"] == "completed"
            run = rows[0]["run_id"]
            assert run
            assert run not in seen
            seen.add(run)
            vs = verdicts_from_records(cases, gold, rows, expected_policy=policy, expected_run=run)
            assert len(rows) == len(operation_plan(cases)) == 171
            assert not any(v.integrity for v in vs)
            assert [v.to_dict() for v in vs] == result["cases"]
            metrics = all_metrics(vs, rows, check_records(rows))
            assert [m.to_dict() for m in metrics] == result["metrics"]
            passed = sum(v.passed for v in vs)
            assert passed == ref["passed"][index]
            if index == 2:
                assert sorted(v.case_id for v in vs if not v.passed) == sorted(
                    ref["final_failures"]
                )
            if arm == "baseline":
                baseline, base_rows = vs, rows
            assert compare_runs(baseline, vs, base_rows, rows)["comparable"]
            v = next(x for x in vs if x.case_id == TARGET)
            assert not v.passed
            searches = [r for r in rows if r["case_id"] == TARGET and r["op"] == "search"]
            assert len(searches) == 2
            assert all(len(r["hits"]) <= r["request"]["top_k"] for r in searches)
            output.append(
                {
                    "stage": "before" if index == 0 else "verified",
                    "arm": arm,
                    "policy": policy,
                    "run": run,
                    "requests": len(rows),
                    "passed": passed,
                    "n": len(vs),
                    "records_sha256": sha(path / "records.json"),
                    "target": v.to_dict(),
                    "response_digest": [r["response_digest"] for r in searches],
                    "body_digest": digest([[h["content"] for h in r["hits"]] for r in searches]),
                    "faults_rejected": corrupt(cases, gold, rows, policy, run)
                    if index == 2 and arm == "full"
                    else [],
                }
            )
    return output


def main() -> None:
    """先锁定合成规则，执行前后重复正式复算并核验文件没有变化。"""
    if not __debug__:
        raise DMSAError("审计不得关闭断言")
    root = Path(os.environ["TEMP"]) / "dmsa-m4-review-r4ls0uyp"
    pre = inputs(root)
    cases = load_cases(ROOT / DATA / "dev_cases.jsonl")
    gold = load_gold(ROOT / DATA / "dev_gold.jsonl")
    case = next(c for c in cases if c.case_id == TARGET)
    formal = simulate(case, gold[TARGET])
    runs = replay(root)
    assert (
        sha(HERE / "budget_b1.py")
        == "4bb581f0e6fd52c755d61f60a918c7a951e6b724725942d41f6d87e8d1140c4a"
    )
    import budget_b1

    proposal = budget_b1.examples()
    assert [a["messages"][0]["content"] for a in case.left.adds] == [
        budget_b1.DEFAULT,
        budget_b1.LINK,
        budget_b1.SPECIAL,
    ]
    assert simulate(case, gold[TARGET]) == formal
    assert replay(root) == runs
    assert inputs(root) == pre
    assert all(all(p["verdict"] == "pass" for p in row["target"]["probes"]) for row in runs)
    grid = formal["role_grid"]
    output = {
        "summary": {
            "case_id": TARGET,
            "distinct_public_cases": 25,
            "batches": len(runs),
            "case_runs": sum(row["n"] for row in runs),
            "operations": sum(row["requests"] for row in runs),
            "target_pair_pass": sum(row["target"]["passed"] for row in runs),
            "target_probes": sum(len(row["target"]["probes"]) for row in runs),
            "target_probes_pass": sum(
                p["verdict"] == "pass" for row in runs for p in row["target"]["probes"]
            ),
            "roles_satisfiable": sum(r["passing_pairs"] > 0 for r in grid),
            "roles_total": len(grid),
            "role_combinations_pass": sum(r["passing_pairs"] for r in grid),
            "role_combinations_total": len(grid) * len(formal["table"]),
            "masks": {"0": "empty", "1": "500", "2": "650", "3": "500+650"},
            "roles": "L500 L650 R500 R650; 0=unmarked 1=optional 2=required",
            "corruptions_rejected": len(runs[-1]["faults_rejected"]),
            "m4_hashseed": 0,
            "repeat": 1,
            "scoring": "public V2 dev only",
        },
        "official_score": None,
        "python": sys.version,
        "formal": formal,
        "runs": runs,
        "proposal": proposal,
        "unchanged_files": len(pre),
        "hashes": pre,
        "identical_rescore": True,
        "same_target_text": [
            a["arm"]
            for a, b in zip(runs[:8], runs[8:], strict=True)
            if a["body_digest"] == b["body_digest"]
        ],
    }
    (HERE / "results.json").write_text(
        json.dumps(output, ensure_ascii=False, indent=2) + "\n", "utf8"
    )


if __name__ == "__main__":
    main()
