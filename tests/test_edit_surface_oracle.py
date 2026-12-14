"""edit_surface_oracle 的真修复行区间抽取与可表达性判定测试。"""

from __future__ import annotations

import subprocess
from pathlib import Path

from benchmarks.coding.edit_surface_oracle import (
    _hunk_verdicts,
    gold_hunks,
    shown_lines,
)

GIT_ID = ["-c", "user.name=t", "-c", "user.email=t@example.com"]


def _commit(repo: Path, files: dict[str, str], message: str) -> str:
    for name, body in files.items():
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, "utf8")
    subprocess.check_call(["git", *GIT_ID, "add", "-A"], cwd=repo)
    subprocess.check_call(["git", *GIT_ID, "commit", "-m", message], cwd=repo)
    return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo).decode().strip()


def _repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.check_call(["git", "init", "-q"], cwd=repo)
    return repo


def test_gold_hunks_reports_source_and_test_spans(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    revision = _commit(
        repo,
        {
            "pkg/mod.py": "a = 1\nb = 2\nc = 3\nd = 4\n",
            "tests/test_mod.py": "def test_a():\n    assert True\n",
        },
        "base",
    )
    task = _commit(
        repo,
        {
            "pkg/mod.py": "a = 1\nb = 22\nc = 3\nd = 4\ne = 5\n",
            "tests/test_mod.py": "def test_a():\n    assert 22\n",
        },
        "task",
    )
    hunks = gold_hunks(repo, {"revision": revision, "task": task})
    assert ("pkg/mod.py", 2, 1) in hunks
    assert ("tests/test_mod.py", 2, 1) in hunks


def test_gold_hunks_insert_and_single_line_defaults(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    revision = _commit(repo, {"pkg/mod.py": "a = 1\nb = 2\n"}, "base")
    task = _commit(repo, {"pkg/mod.py": "a = 1\na2 = 1\nb = 2\n"}, "task")
    hunks = gold_hunks(repo, {"revision": revision, "task": task})
    assert hunks == [("pkg/mod.py", 1, 0)]


def test_gold_hunks_no_change_and_non_python_excluded(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    revision = _commit(repo, {"pkg/mod.py": "a = 1\n", "README.md": "one\n"}, "base")
    task = _commit(repo, {"pkg/mod.py": "a = 1\n", "README.md": "two\n"}, "task")
    assert gold_hunks(repo, {"revision": revision, "task": revision}) == []
    assert gold_hunks(repo, {"revision": revision, "task": task}) == []


def test_shown_lines_rebuilds_numbers_and_ignores_noise() -> None:
    sources = {
        "pkg/a.py": "12|x = 1\n13|y = 2\nnoise\n0|bad\nx|bad",
        "pkg/b.py": "",
    }
    assert shown_lines(sources) == {"pkg/a.py": {12, 13}, "pkg/b.py": set()}


def test_hunk_verdicts_modify_shown_and_unshown() -> None:
    verdicts = _hunk_verdicts(
        [("pkg/a.py", 2, 2), ("pkg/a.py", 9, 1)],
        {"pkg/a.py"},
        {"pkg/a.py": {2, 3, 9}},
    )
    assert verdicts[0] == {
        "hunk": "pkg/a.py:2+2",
        "kind": "modify",
        "file_in_surface": True,
        "expressible": True,
        "reason": "lines_shown",
    }
    partial = _hunk_verdicts(
        [("pkg/a.py", 2, 2)], {"pkg/a.py"}, {"pkg/a.py": {2}}
    )[0]
    assert partial["expressible"] is False
    assert partial["reason"] == "lines_unshown"


def test_hunk_verdicts_insert_anchor_variants() -> None:
    shown = _hunk_verdicts(
        [("pkg/a.py", 10, 0), ("pkg/a.py", 20, 0)],
        {"pkg/a.py"},
        {"pkg/a.py": {11}},
    )
    assert shown[0]["expressible"] is True
    assert shown[0]["reason"] == "anchor_shown"
    assert shown[1]["expressible"] is False
    assert shown[1]["reason"] == "anchor_unshown"


def test_hunk_verdicts_excludes_test_and_other_paths() -> None:
    verdict = _hunk_verdicts(
        [("tests/test_a.py", 1, 1)], {"pkg/a.py"}, {"pkg/a.py": {1}}
    )[0]
    assert verdict == {"hunk": "tests/test_a.py:1+1", "kind": "test_or_other"}
