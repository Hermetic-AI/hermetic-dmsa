"""Materialize benign public regression tasks. Only the judge receives post-change tests."""

from __future__ import annotations

import argparse
import ast
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from typing import Any
from xml.etree import ElementTree

try:
    import tomllib
except ImportError:
    import tomli as tomllib

PLATFORMDIRS_VERSION = '__version__ = "0+replay"\n__version_tuple__ = (0,)\nversion = __version__\n'

# Each row was chosen by public change description, before any solver output.
COMMITS = {
    "click": ("c53d373 f67c2bb", "90a2973 684b3f5"),
    "more-itertools": ("c629214 fbd5513", "842a2b1 5e6ae76"),
    "attrs": ("97f8d17 af9c510 ce89f5d 09161fc", "dbb25ce 48b8611 a572c3a 5bab46d"),
    "packaging": ("cf2cdf0 5a7d338 9afc187 fa52d72", "46167dc 7d0611d 14323fc eb7b2cb"),
    "platformdirs": ("6e7f7e8 6b9bddf e8c70dd 7fbe87d", "d279747 08c3f4b 7a47ac4 f6b900e"),
    "babel": ("06f227c 01a520a 1208865 93846a2", "e61e7a2 12a14b6 c210d07 98b9562"),
}


def git(repo: Path, *args: str) -> bytes:
    """Read an object from the pinned local clone."""
    return subprocess.check_output(["git", *args], cwd=repo)


def parent_test(root: Path, path: str) -> str | None:
    """按历史测试出处只读父版本的测试；拒绝越界、符号链接和非测试路径。"""
    file = Path(path)
    if (
        file.is_absolute()
        or ".." in file.parts
        or not file.parts
        or file.parts[0] not in ("tests", "test")
        or file.suffix != ".py"
        or ":" in path
        or "\\" in path
    ):
        return None
    candidate = root.resolve() / file
    if candidate.resolve() != candidate.absolute() or not candidate.is_file():
        return None
    return candidate.read_text("utf8")


def checkout(repo: Path, revision: str, root: Path) -> None:
    """Materialize a clean source tree with the required data-only build fixtures."""
    with zipfile.ZipFile(io.BytesIO(git(repo, "archive", "--format=zip", revision))) as archive:
        archive.extractall(root)
    if repo.name == "babel":
        assets = repo.parent.parent / "locale-fixtures" / "babel"
        if assets.is_dir():
            # Locale data from a prior published wheel, identical across solver arms.
            for file in [assets / "global.dat", *(assets / "locale-data").glob("*.dat")]:
                dest = root / "babel" / file.relative_to(assets)
                if not dest.exists():
                    try:
                        dest.hardlink_to(file)
                    except OSError:
                        shutil.copyfile(file, dest)
    if repo.name == "platformdirs":
        generated = root / "src" / "platformdirs" / "version.py"
        if not generated.exists():
            generated.write_text(PLATFORMDIRS_VERSION, encoding="utf8")
    if repo.name == "humanize":
        package = root / "src" / "humanize"
        if package.is_dir():
            generated = package / "_version.py"
            if not generated.exists():
                generated.write_text('__version__ = "0+replay"\n', encoding="utf8")
            metadata = package.parent / "humanize-0+replay.dist-info"
            metadata.mkdir(exist_ok=True)
            (metadata / "METADATA").write_text(
                "Metadata-Version: 2.1\nName: humanize\nVersion: 0+replay\n", encoding="utf8"
            )


def test_nodes(code: bytes) -> dict[str, str]:
    """Map public pytest node names to syntax, including their decorators."""
    result = {}
    for item in ast.parse(code).body:
        members = item.body if isinstance(item, ast.ClassDef) else [item]
        prefix = item.name + "::" if isinstance(item, ast.ClassDef) else ""
        for member in members:
            if isinstance(member, ast.FunctionDef) and member.name.startswith("test"):
                result[prefix + member.name] = ast.dump(member)
    return result


def independent_tests(
    repo: Path,
    revision: str,
    root: Path,
    nodes: list[str],
    *,
    trace: bool = False,
    case_outcomes: dict[str, str] | None = None,
) -> tuple[int, str]:
    """Overlay the upstream test modules only after editing; classify skips/setup separately."""
    for name in {n.split("::")[0] for n in nodes}:
        file = root / name
        file.parent.mkdir(exist_ok=True, parents=True)
        file.write_bytes(git(repo, "show", f"{revision}:{name}"))
    with tempfile.TemporaryDirectory() as config:
        project = root / "pyproject.toml"
        mode = None
        if project.is_file():
            mode = (
                tomllib.loads(project.read_text("utf8"))
                .get("tool", {})
                .get("pytest", {})
                .get("ini_options", {})
                .get("asyncio_mode")
            )
        async_args = []
        if mode in ("auto", "strict") and importlib.util.find_spec("pytest_asyncio"):
            async_args = ["-p", "pytest_asyncio.plugin", "-o", "asyncio_mode=" + mode]
        ini = Path(config, "pytest.ini")
        ini.write_text("[pytest]\n", encoding="utf8")
        xml = Path(config, "junit.xml")
        env = {
            **os.environ,
            "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
            "PYTHONUTF8": "1",
            "PYTHONPATH": os.pathsep.join(map(str, (root / "src", root))),
        }
        run = subprocess.run(
            [
                sys.executable,
                "-m",
                "pytest",
                "-p",
                "hypothesis.extra.pytestplugin",
                *async_args,
                *(["-p", "pytest_mock"] if importlib.util.find_spec("pytest_mock") else []),
                "-c",
                str(ini),
                "--rootdir",
                str(root.resolve()),
                "--confcutdir",
                str(root.resolve()),
                "-q",
                "--tb=short" if trace else "--tb=line",
                "--junitxml",
                str(xml),
                *nodes,
            ],
            cwd=root,
            env=env,
            capture_output=True,
            timeout=120,
        )
        detail = (run.stdout + run.stderr).decode("utf8", "replace")[-1800:]
        if trace:
            # Keep pytest's collection stack even when dozens of "no collectors" lines follow.
            detail = (
                run.stdout.decode("utf8", "replace")[-24000:]
                + run.stderr.decode("utf8", "replace")[:4000]
            )
        if run.returncode not in (0, 1) or not xml.exists():
            return 2, detail
        cases = ElementTree.parse(xml).findall(".//testcase")
        if any(
            "async def functions are not natively supported" in (f.get("message") or "")
            for c in cases
            for f in c.findall("failure")
        ):
            return 2, detail
        if not cases or any(c.find("error") is not None for c in cases):
            return 2, detail
        if all(c.find("skipped") is not None for c in cases):
            return 2, detail
        if case_outcomes is not None:
            cases_by_name = {
                c.attrib["name"]: "skipped"
                if c.find("skipped") is not None
                else "failed"
                if c.find("failure") is not None
                else "passed"
                for c in cases
            }
            if len(cases_by_name) != len(cases):
                return 2, "non-unique test case names in paired audit"
            case_outcomes.update(cases_by_name)
        return run.returncode, detail


def candidate(repo: Path, ref: str, kind: str) -> dict[str, Any]:
    """Find upstream tests whose bodies or decorators changed at this revision."""
    revision = git(repo, "rev-parse", ref).decode().strip()
    parent = git(repo, "rev-parse", ref + "^").decode().strip()
    files = (
        git(repo, "diff", "--diff-filter=ACMRT", "--name-only", parent, revision)
        .decode()
        .splitlines()
    )
    tests = [p for p in files if "tests" in Path(p).parts[:-1] and Path(p).match("test_*.py")]
    old_files = (
        set(git(repo, "ls-tree", "-r", "--name-only", parent, *tests).decode().splitlines())
        if tests
        else set()
    )
    nodes = []
    for path in tests:
        before = test_nodes(git(repo, "show", parent + ":" + path)) if path in old_files else {}
        for name, tree in test_nodes(git(repo, "show", revision + ":" + path)).items():
            if before.get(name) != tree:
                nodes.append(path + "::" + name)
    return {
        "repo": repo.name,
        "task": revision,
        "revision": parent,
        "kind": kind,
        "nodes": nodes,
        "split": "dev" if repo.name in ("click", "more-itertools") else "holdout",
        "query": git(repo, "show", "-s", "--format=%s", revision).decode("utf8").strip(),
    }


def verify(repo: Path, task: dict[str, Any]) -> dict[str, Any]:
    """Reject invalid baselines even when pytest exits one during fixture setup."""
    if not task["nodes"]:
        return {"status": "no_changed_tests"}
    result = {}
    for side, ref in (("gold", "task"), ("base", "revision")):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            checkout(repo, task[ref], root)
            result[side], result[side + "_log"] = independent_tests(
                repo, task["task"], root, task["nodes"]
            )
    return dict(
        status="ready" if (result["gold"], result["base"]) == (0, 1) else "invalid", **result
    )


def main() -> None:
    """Run the benchmark stage selected on the command line."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("lab", type=Path)
    parser.add_argument("--retry", action="store_true")
    args = parser.parse_args()
    cases = args.lab / "cases"
    cases.mkdir(parents=True, exist_ok=True)
    for repo, lists in COMMITS.items():
        for kind, refs in zip(("bug", "feature"), lists, strict=True):
            for ref in refs.split():
                out = cases / (repo + "-" + ref + ".json")
                if out.exists() and (
                    not args.retry or json.loads(out.read_text("utf8"))["status"] == "ready"
                ):
                    continue
                task = candidate(args.lab / "sources" / repo, ref, kind)
                try:
                    check = verify(args.lab / "sources" / repo, task)
                except (OSError, subprocess.SubprocessError) as exc:
                    check = {"status": "infra", "detail": str(exc)}
                out.write_text(json.dumps({**task, **check}, indent=2), encoding="utf8")
                print(repo, ref, check["status"], flush=True)


if __name__ == "__main__":
    main()
