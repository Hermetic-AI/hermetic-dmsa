"""把公开反例的候选补丁应用到空临时副本，回归结果与 M5 验收分开。"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from m5_run import BASE, HERE, check_source, content, sha, store

PATTERNS = (
    "test_m4_*.py",
    "test_scope*.py",
    "test_claim*.py",
    "test_support*.py",
    "test_recheck*.py",
    "test_sets*.py",
    "test_span*.py",
    "test_source_span.py",
    "test_joint_01_05.py",
    "test_fact_temporal_replay.py",
    "test_coding_memory_dense.py",
    "test_coding_memory.py",
    "test_coding_memory_retrieval.py",
    "test_fact_supersede.py",
    "test_fact_support.py",
    "test_memory_governance.py",
    "test_evidence_sets.py",
    "test_evidence_render.py",
    "test_evidence_expansion.py",
)


def prepare(dest: Path, base: Path) -> None:
    """只复制已核验产品和公开回归测试，排除评测题目录。"""
    src = base / "verified"
    for name in content(src / "snapshot.json"):
        if name.startswith("src/") or name == "pyproject.toml":
            (dest / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src / name, dest / name)
    (dest / "tests").mkdir()
    fixture = Path("docs/note/1214创新方向/design/proposal-fixtures.json")
    (dest / fixture).parent.mkdir(parents=True)
    shutil.copyfile(fixture, dest / fixture)
    (dest / "tools").mkdir()
    for helper in Path("tools").glob("support_*.py"):
        shutil.copyfile(helper, dest / helper)
    for p in Path("tests").glob("*.py"):
        if "confirmation" in p.name or "eval06" in p.name:
            continue
        shutil.copyfile(p, dest / "tests" / p.name)
    for k, h in content(HERE.parent / "m4-comparison.json")["tests_sha256"].items():
        assert sha(dest / k) == h


def apply(dest: Path, patches: list[Path]) -> list[str]:
    """核对文件范围，防止不同补丁覆盖同一处或改写既有测试。"""
    changed: set[str] = set()
    for patch in patches:
        cmd = ["git", "apply", "--whitespace=error", str(patch.resolve())]
        summary = subprocess.check_output([*cmd[:2], "--numstat", cmd[-1]], cwd=dest)
        paths = {r.split("\t")[-1] for r in summary.decode().splitlines()}
        assert paths
        assert not changed.intersection(paths)
        for path in paths:
            assert path.startswith("src/dmsa/memory/") or (
                path.startswith("tests/test_") and not (dest / path).exists()
            )
            assert path.endswith(".py")
        subprocess.run([*cmd[:2], "--check", *cmd[2:]], cwd=dest, check=True)
        subprocess.run(cmd, cwd=dest, check=True)
        changed.update(paths)
    for path in changed:
        assert len((dest / path).read_text("utf8").splitlines()) <= 300
    return sorted(changed)


def main() -> None:
    """在隔离目录运行类型、格式与断言检查，保留分母和原始输出。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--base", type=Path, default=BASE)
    parser.add_argument("patches", type=Path, nargs="+")
    a = parser.parse_args()
    out = a.out.resolve()
    snapshot = check_source(a.base)
    out.mkdir(exist_ok=False)
    dest = Path(tempfile.mkdtemp(prefix="m5-joint-")).resolve()
    prepare(dest, a.base)
    files = apply(dest, a.patches)
    runs = sorted(
        {p.as_posix() for pat in PATTERNS for p in Path("tests").glob(pat)}
        | {f for f in files if f.startswith("tests/")}
    )
    env = {
        **os.environ,
        "PYTHONPATH": os.pathsep.join([str(dest), str(dest / "src")]),
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONUTF8": "1",
        "PYTHONHASHSEED": "0",
        "HF_HUB_OFFLINE": "1",
        "TRANSFORMERS_OFFLINE": "1",
        "DMSA_RSI_MODELS": "false",
        "COVERAGE_FILE": str(dest / ".coverage"),
    }
    py = [sys.executable, "-B"]
    origin = (
        "import dmsa;from pathlib import Path;"
        "assert Path(dmsa.__file__).resolve().is_relative_to(Path.cwd().resolve()/'src')"
    )
    subprocess.run([*py, "-c", origin], cwd=dest, env=env, check=True)
    commands = {
        "ruff": [*py, "-m", "ruff", "check", "--no-cache", *files],
        "format": [*py, "-m", "ruff", "format", "--check", "--no-cache", *files],
        "mypy": [
            *py,
            "-m",
            "mypy",
            "--strict",
            "--follow-imports=silent",
            "--cache-dir",
            os.devnull,
            *files,
        ],
        "tests": [
            *py,
            "-m",
            "pytest",
            "-q",
            "-o",
            "addopts=",
            "-p",
            "no:cacheprovider",
            "--tb=short",
            *runs,
        ],
    }
    results = {}
    for key, cmd in commands.items():
        run = subprocess.run(
            cmd, cwd=dest, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT
        )
        (out / f"{key}.log").write_bytes(run.stdout)
        results[key] = run.returncode
        sys.stdout.write(f"{key}: {run.returncode}\n")
        sys.stdout.flush()
    store(
        out / "run.json",
        {
            "official_score": None,
            "snapshot": snapshot[-1],
            "candidate": str(dest),
            "patches": {str(p): sha(p) for p in a.patches},
            "changed": {f: sha(dest / f) for f in files},
            "tests": runs,
            "exit": results,
        },
    )
    assert check_source(a.base) == snapshot
    sys.exit(int(any(results.values())))


if __name__ == "__main__":
    if not __debug__:
        sys.exit("校验需要启用断言")
    main()
