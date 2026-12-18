"""在联合候选上重放 M4 的 24 组公开回归，不接触 M5 新题。"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from m5_run import BASE, HERE, V2, check_source, content, sha, store


def replay(root: Path, group: dict[str, Any]) -> dict[str, Any]:
    """按相同请求计划和策略回放，并保留逐题得失。"""
    suite, arm = group["suite"], group["arm"]
    assert suite in {"v2", "confirmation", "confirmation-extra"}
    folder = f"{suite}-{arm}"
    cmd = [
        sys.executable,
        "-B",
        "-m",
        "benchmarks.memory_api.replay",
        "--repeat",
        "1",
        "--arm",
        arm,
        "--out-dir",
        folder,
    ]
    if suite == "v2":
        cmd.extend(["--cases", str(V2 / "dev_cases.jsonl"), "--gold", str(V2 / "dev_gold.jsonl")])
    else:
        cmd.extend(["--suite", suite])
    env = {
        **os.environ,
        "PYTHONPATH": os.pathsep.join([str(root), str(root / "src")]),
        "DMSA_RSI_MODELS": "false",
        "HF_HUB_OFFLINE": "1",
        "TRANSFORMERS_OFFLINE": "1",
        "PYTHONHASHSEED": "0",
        "PYTHONUTF8": "1",
    }
    subprocess.run(cmd, cwd=root, env=env, stdout=subprocess.DEVNULL, check=True)
    doc = content(root / folder / "results.json")
    assert doc["recompute_from_records_identical"]
    assert doc["official_score"] is None
    assert not any(c["integrity"] for c in doc["cases"])
    assert not next(x for x in doc["metrics"] if x["name"] == "run_incomplete")["numerator"]
    assert len(doc["cases"]) == group["total"]
    flags = doc["features_observed"]
    assert [
        flags[k]
        for k in ("scope_revision", "recheck", "evidence_sets", "source_span", "support_state")
    ] == group["switches_01_02_03_04_05"]
    before = set(group["final_failures"])
    after = {c["case_id"] for c in doc["cases"] if not c["passed"]}
    return {
        "suite": suite,
        "arm": arm,
        "total": group["total"],
        "prior": group["passed"][-1],
        "candidate": group["total"] - len(after),
        "won": sorted(before - after),
        "lost": sorted(after - before),
        "failed": sorted(after),
    }


def check(path: Path, base: Path) -> None:
    """评测文件只来自已核验快照，产品取联合验证过的临时副本。"""
    check_source(base)
    run = content(path / "run.json")
    dest = Path(run["candidate"])
    ref = content(HERE.parent / "m4-comparison.json")
    assert not any(run["exit"].values())
    src = base / "verified"
    with tempfile.TemporaryDirectory(prefix="m5-known-") as tmp:
        root = Path(tmp).resolve()
        for filename, before in content(src / "snapshot.json").items():
            if filename.startswith("src/"):
                continue
            (root / filename).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src / filename, root / filename)
            assert sha(root / filename) == before
        shutil.copytree(dest / "src", root / "src")
        known = content(src / "snapshot.json")
        expected = {k: v for k, v in {**known, **run["changed"]}.items() if k.startswith("src/")}
        assert expected == {
            p.relative_to(root).as_posix(): sha(p) for p in (root / "src").rglob("*.py")
        }
        with ThreadPoolExecutor(max_workers=3) as pool:
            rows = list(pool.map(lambda g: replay(root, g), ref["runs"]))
        assert len(rows) == 24
        store(path / "public.json", {"official_score": None, "runs": rows})
        sys.stdout.write(json.dumps([r for r in rows if r["won"] or r["lost"]]))


if __name__ == "__main__":
    if not __debug__:
        sys.exit("校验需要启用断言")
    check(Path(sys.argv[1]), Path(sys.argv[2]) if len(sys.argv) > 2 else BASE)
