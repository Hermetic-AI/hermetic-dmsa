"""在已核验的 M4 副本上按固定策略回放，每组独立进程，每侧独立空库。"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
BASE = Path(tempfile.gettempdir()) / "dmsa-m4-review-r4ls0uyp"
V2 = Path("benchmarks/memory_api/eval06_delivery/v2")
SWITCHES = ("scope_revision", "recheck", "evidence_sets", "source_span", "support_state")
ARMS = {
    "baseline": "00000",
    "only_01": "10000",
    "only_05": "00001",
    "core_01_05": "10001",
    "core_02": "11001",
    "core_03": "10101",
    "core_04": "10011",
    "full": "11111",
    "before_off": "00000",
    "minus_01": "01111",
    "minus_02": "10111",
    "minus_03": "11011",
    "minus_04": "11101",
    "minus_05": "11110",
    "core_sync": "10002",
}


def sha(path: Path) -> str:
    """用文件原始字节计算摘要。"""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def content(path: Path) -> dict[str, Any]:
    """读取本地记录。"""
    return dict(json.loads(path.read_bytes()))


def store(path: Path, data: Any) -> None:
    """只新建文件，不覆盖历史实验。"""
    with path.open("x", encoding="utf8") as stream:
        json.dump(data, stream, ensure_ascii=False, indent=2)
        stream.write("\n")


def check_source(base: Path) -> list[str]:
    """只允许 M4 交接时的两个副本，固定评测与源文件。"""
    ref = content(HERE.parent / "m4-comparison.json")
    snapshots = []
    for root, stage in ((base, 0), (base / "verified", 2)):
        file = root / "snapshot.json"
        assert sha(file) == ref["snapshot_sha256"][stage]
        snapshot = content(file)
        for name, value in snapshot.items():
            assert sha(root / name) == value, name
        actual = {p.relative_to(root).as_posix() for p in (root / "src").rglob("*.py")}
        actual.update(p.relative_to(root).as_posix() for p in (root / "benchmarks").rglob("*.py"))
        assert actual == {k for k in snapshot if k.endswith(".py")}
        snapshots.append(sha(file))
    return snapshots


def sources(smoke: bool, base: Path) -> tuple[Path, Path]:
    """预演只看公开开发题，正式题须与独立审核的两个摘要一致。"""
    if smoke:
        folder = base / "verified" / V2
        return folder / "dev_cases.jsonl", folder / "dev_gold.jsonl"
    return HERE / "new/cases.jsonl", HERE / "new/gold.jsonl"


def run_arm(name: str, output: Path) -> None:
    """记录五项开关、逐项操作和判定，再从落盘内容独立复算。"""
    import dmsa
    from benchmarks.memory_api import spec
    from benchmarks.memory_api.cli_run import _run_once, all_metrics
    from benchmarks.memory_api.compare import verdicts_from_records
    from benchmarks.memory_api.verbatim import check_records

    info = content(output / "manifest.json")
    assert info["arms"] == ARMS
    assert info["runner"] == sha(Path(__file__))
    assert sha(Path("snapshot.json")) == info["sources"][0 if name == "before_off" else 1]
    assert Path(dmsa.__file__).resolve().is_relative_to(Path.cwd() / "src")
    assert Path(spec.__file__).resolve().is_relative_to(Path.cwd() / "benchmarks")
    src, target = Path(info["cases"]), Path(info["gold"])
    assert [sha(src), sha(target)] == info["inputs"]
    cases, gold = spec.load_cases(src), spec.load_gold(target)
    spec.match_gold(cases, gold)
    if info["smoke"]:
        cases = cases[:3]
        gold = {c.case_id: gold[c.case_id] for c in cases}
    else:
        counts = Counter(c.family for c in cases)
        assert len(counts) == 12
        assert set(counts.values()) == {20}
    policy = {s: int(v) for s, v in zip(SWITCHES, ARMS[name], strict=True)}
    env = {"DMSA_FEATURE_" + k.upper(): str(v) for k, v in policy.items()}
    with tempfile.TemporaryDirectory(prefix="m5-db-") as tmp:
        records, verdicts, actual = _run_once(cases, gold, Path(tmp), env)
    archive = output / f"{name}.json.gz"
    with gzip.open(archive, "xt", encoding="utf8", compresslevel=5) as stream:
        json.dump(records, stream, ensure_ascii=False)
    assert actual == policy, (name, actual, policy)
    run_id = records[0]["run_id"]
    with gzip.open(archive, "rt", encoding="utf8") as stream:
        reloaded = json.load(stream)
    check = verdicts_from_records(
        cases, gold, reloaded, expected_policy=policy, expected_run=run_id
    )
    assert [v.to_dict() for v in verdicts] == [v.to_dict() for v in check]
    assert len(check) == len(cases)
    assert not any(v.integrity for v in check)
    metrics = {m.name: m.to_dict() for m in all_metrics(check, reloaded, check_records(reloaded))}
    assert metrics == {
        m.name: m.to_dict() for m in all_metrics(verdicts, records, check_records(records))
    }
    record = {
        "arm": name,
        "features": actual,
        "archive_sha256": sha(archive),
        "run_id": run_id,
        "metrics": metrics,
        "official_score": None,
        "operations": len(records),
        "families": {c.case_id: c.family for c in cases},
        "recomputed": True,
        "cases": [v.to_dict() for v in check],
    }
    store(output / f"{name}.json", record)
    sys.stdout.write(f"{name} {len(check)} pairs, {len(records)} operations\n")


def launch(output: Path, base: Path, smoke: bool, workers: int) -> None:
    """固定每次重放唯一的输入，再启动隔离子进程。"""
    snapshots = check_source(base)
    src, target = sources(smoke, base)
    hashes = [sha(src), sha(target)]
    if not smoke:
        frozen = content(HERE / "approval.json")
        assert hashes == frozen["inputs"]
        assert frozen["approved"] is True
        assert frozen["runner"] == sha(Path(__file__))
        assert frozen["analysis"] == sha(HERE / "m5_stats.py")
    output.mkdir(exist_ok=False)
    store(
        output / "manifest.json",
        {
            "smoke": smoke,
            "sources": snapshots,
            "arms": ARMS,
            "cases": str(src),
            "gold": str(target),
            "inputs": hashes,
            "runner": sha(Path(__file__)),
            "seed": 0,
            "workers": workers,
            "analysis": sha(HERE / "m5_stats.py"),
            "official_score": None,
        },
    )

    def execute(arm: str) -> None:
        root = base if arm == "before_off" else base / "verified"
        env = {
            **os.environ,
            "PYTHONPATH": os.pathsep.join([str(root), str(root / "src")]),
            "PYTHONHASHSEED": "0",
            "PYTHONUTF8": "1",
            "DMSA_RSI_MODELS": "false",
            "HF_HUB_OFFLINE": "1",
            "TRANSFORMERS_OFFLINE": "1",
        }
        cmd = [sys.executable, "-B", str(Path(__file__).resolve()), str(output), "--arm", arm]
        subprocess.run(cmd, env=env, cwd=root, check=True)

    with ThreadPoolExecutor(max_workers=workers) as pool:
        list(pool.map(execute, ARMS))
    assert check_source(base) == snapshots
    assert hashes == [sha(src), sha(target)]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--base", type=Path, default=BASE)
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--arm", choices=ARMS)
    parser.add_argument("--smoke", action="store_true")
    args = parser.parse_args()
    if not __debug__:
        parser.error("校验需要启用断言")
    if args.arm:
        run_arm(args.arm, args.output.resolve())
    else:
        launch(args.output.resolve(), args.base.resolve(), args.smoke, args.workers)
