"""截止点可见性校验的测试（方案 §2.2: 禁止用未来的修复结果补过去的记忆）.

覆盖: 链序口径的四类结论、批量审计与违规清单、git 祖先口径（临时真实仓库）。
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from benchmarks.coding.cutoff_visibility import (
    FUTURE_COMMIT,
    MISSING,
    UNKNOWN,
    VISIBLE,
    audit_check,
    audit_plan,
    git_is_ancestor,
)
from dmsa.errors import DMSAError

CHAIN = ["c1", "c2", "c3", "c4"]


def test_chain_order_visibility() -> None:
    """正常路径: 链序口径下解决点不晚于截止点即可见, 晚于即违规."""
    assert audit_check("c3", "c2", chain=CHAIN) == VISIBLE
    assert audit_check("c3", "c3", chain=CHAIN) == VISIBLE
    assert audit_check("c2", "c3", chain=CHAIN) == FUTURE_COMMIT


def test_missing_resolution_and_unknown_cutoff() -> None:
    """边界条件: 找不到解决点记缺失; 截止点不在链上无法判定."""
    assert audit_check("c3", None, chain=CHAIN) == MISSING
    assert audit_check("ghost", "c2", chain=CHAIN) == UNKNOWN
    assert audit_check(None, "c2", chain=CHAIN) == UNKNOWN
    assert audit_check("c3", "c2") == UNKNOWN  # 既无链也无仓库


def test_audit_plan_reports_violations_and_missing() -> None:
    """正常路径: 批量审计给出逐行结论、按状态计数与违规清单."""
    rows = [
        {"check": "tests/test_a.py::t1", "cutoff": "c3", "resolution": "c2", "chain": CHAIN},
        {"check": "tests/test_a.py::t2", "cutoff": "c2", "resolution": "c4", "chain": CHAIN},
        {"check": "tests/test_b.py::t3", "cutoff": "c3", "resolution": None, "chain": CHAIN},
    ]
    report = audit_plan(rows)
    assert report["counts"] == {VISIBLE: 1, FUTURE_COMMIT: 1, MISSING: 1, UNKNOWN: 0}
    assert report["future_commit_checks"] == ["tests/test_a.py::t2"]
    assert report["missing_checks"] == ["tests/test_b.py::t3"]


def _git(repo: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(repo), *args], capture_output=True, text=True, check=True
    )
    return result.stdout.strip()


@pytest.fixture
def git_repo(tmp_path: Path) -> tuple[Path, str, str]:
    """建一个两提交的临时仓库, 返回(路径, 根提交, 后继提交)."""
    repo = tmp_path / "repo"
    repo.mkdir()
    ident = ["-c", "user.name=t", "-c", "user.email=t@example.com"]
    _git(repo, "init", "-q")
    (repo / "f.txt").write_text("one", encoding="utf8")
    _git(repo, *ident, "add", ".")
    _git(repo, *ident, "commit", "-qm", "c1")
    root = _git(repo, "rev-parse", "HEAD")
    (repo / "f.txt").write_text("two", encoding="utf8")
    _git(repo, *ident, "add", ".")
    _git(repo, *ident, "commit", "-qm", "c2")
    child = _git(repo, "rev-parse", "HEAD")
    return repo, root, child


def test_git_ancestor_visibility(git_repo: tuple[Path, str, str]) -> None:
    """正常路径: git 祖先口径下根提交对后继提交可见, 反向即违规."""
    repo, root, child = git_repo
    assert git_is_ancestor(repo, root, child) == VISIBLE
    assert git_is_ancestor(repo, child, root) == FUTURE_COMMIT


def test_git_unknown_commit_reports_unknown(git_repo: tuple[Path, str, str]) -> None:
    """异常路径: git 调用失败（提交不存在）时抛错由上层记 unknown, 不猜测."""
    repo, root, _ = git_repo
    with pytest.raises(DMSAError, match="git ancestry check failed"):
        git_is_ancestor(repo, root, "deadbeef" * 5)
