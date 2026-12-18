"""在隔离快照中复跑已见三套与修订开发集，每组独立进程。"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = Path("benchmarks/memory_api")
DELIVERY = PACKAGE / "eval06_delivery"


def snapshot(target: Path) -> None:
    """只复制产品代码、评测代码和明确列出的已见题。"""
    files = list(Path("src/dmsa").rglob("*.py")) + list(PACKAGE.glob("*.py"))
    files.extend([Path("benchmarks/__init__.py"), Path("pyproject.toml")])
    for prefix in ("", "confirmation_", "confirmation_extra_"):
        files.extend(PACKAGE / f"data/{prefix}{kind}.jsonl" for kind in ("cases", "gold"))
    files.extend(DELIVERY / f"v2/dev_{kind}.jsonl" for kind in ("cases", "gold"))
    hashes = {}
    for path in files:
        if not path.exists() and path == Path("benchmarks/__init__.py"):
            continue
        dest = target / path
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, dest)
        hashes[path.as_posix()] = hashlib.sha256(dest.read_bytes()).hexdigest()
    (target / "snapshot.json").write_text(json.dumps(hashes, indent=2), "utf8")


def matrix(output: Path) -> None:
    """先冻结源码，再按旧版 28 项及修订开发集 8 项运行。"""
    output.mkdir(parents=True, exist_ok=False)
    plan = json.loads(Path("docs/note/1214创新方向/plan-1215/evidence.json").read_text("utf8"))
    runs = sorted(plan["runs"], key=lambda r: r["arm"] != "baseline")
    runs += [
        {"folder": "v2-" + r["arm"], "arm": r["arm"], "suite": "v2"}
        for r in runs
        if r["suite"] == "dev" and not r["folder"].endswith(("-1", "-42"))
    ]
    assert len(runs) == 36
    with (
        TemporaryDirectory(prefix="eval06-") as tmp,
        ZipFile(output / "matrix.zip", "x", ZIP_DEFLATED) as archive,
    ):
        root = Path(tmp)
        snapshot(root)
        archive.write(root / "snapshot.json", "snapshot.json")
        for r in runs:
            folder, arm, suite = r["folder"], r["arm"], r["suite"]
            seed = folder.rsplit("-", 1)[-1]
            seed = seed if seed.isdigit() else "0"
            cmd = [
                sys.executable,
                "-B",
                "-m",
                "benchmarks.memory_api.replay",
                "--arm",
                arm,
                "--out-dir",
                folder,
                "--repeat",
                "1",
            ]
            if suite == "v2":
                cmd += [
                    "--cases",
                    str(DELIVERY / "v2/dev_cases.jsonl"),
                    "--gold",
                    str(DELIVERY / "v2/dev_gold.jsonl"),
                ]
            else:
                cmd += ["--suite", suite]
            if arm != "baseline" and seed == "0":
                cmd += ["--compare", f"{suite}-baseline/results.json"]
            env = {**os.environ, "PYTHONPATH": str(root / "src"), "PYTHONHASHSEED": seed}
            with (output / "progress.log").open("a", encoding="utf8") as log:
                log.write(folder + "\n")
                log.flush()
                subprocess.run(cmd, cwd=root, env=env, check=True, stdout=log, stderr=log)
            result = json.loads((root / folder / "results.json").read_text("utf8"))
            assert result["recompute_from_records_identical"]
            assert result["official_score"] is None
            assert not any(v["integrity"] for v in result["cases"]), folder
            if "--compare" in cmd:
                assert (
                    result["comparison"]["comparable"]
                    or result["comparison"]["reason"] == "存在未决检索点"
                ), folder
            for name in ("results.json", "records.json", "summary.csv", "conditions.jsonl"):
                archive.write(root / folder / name, folder + "/" + name)


if __name__ == "__main__":
    matrix(Path(sys.argv[1]).resolve())
