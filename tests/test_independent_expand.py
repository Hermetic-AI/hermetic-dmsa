"""独立确认集扩样挖矿与冻结的测试。"""

import subprocess
from pathlib import Path

import pytest

from benchmarks.coding.independent_expand import (
    freeze,
    mine,
    title_kind,
)
from dmsa.errors import DMSAError


def _git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-C", str(repo), *args], check=True, capture_output=True
    )


def _commit(repo: Path, message: str) -> None:
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", message)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """父版失败 / 修复版通过的迷你仓, 另有一条不改判定的无效候选.

    祖先历史含一条与查询词面重合的提交(relevant)和一条无重合的(noise),
    供 ``public_history.history`` 同时产出两种历史.
    """
    root = tmp_path / "boltons"
    root.mkdir()
    _git(root, "init")
    _git(root, "config", "user.email", "t@example.com")
    _git(root, "config", "user.name", "t")
    (root / "readme.txt").write_text("x\n", encoding="utf-8")
    _commit(root, "初始化仓库")
    (root / "src").mkdir()
    (root / "tests").mkdir()
    (root / "src" / "lib.py").write_text("def f():\n    return 1\n", encoding="utf-8")
    (root / "tests" / "test_lib.py").write_text(
        "from lib import f\n\n\ndef test_f():\n    assert f() == 1\n", encoding="utf-8"
    )
    _commit(root, "return value handling module")
    (root / "src" / "fmt.py").write_text("def fmt(x):\n    return x\n", encoding="utf-8")
    _commit(root, "add unicode formatting helpers")
    (root / "src" / "lib.py").write_text("def f():\n    return 2\n", encoding="utf-8")
    (root / "tests" / "test_lib.py").write_text(
        "from lib import f\n\n\ndef test_f():\n    assert f() == 2\n", encoding="utf-8"
    )
    _commit(root, "fix wrong return value")
    (root / "tests" / "test_lib.py").write_text(
        "from lib import f\n\n\ndef test_f():\n    assert f() == 2 - 1\n",
        encoding="utf-8",
    )
    _commit(root, "add alt assertion")
    _git(root, "commit", "--allow-empty", "-m", "Merge branch x")
    return root


def test_title_kind() -> None:
    assert title_kind("fix wrong return value") == "bug"
    assert title_kind("Add feature flag") == "feature"
    assert title_kind("Merge branch x") is None
    assert title_kind("Bump dependency") is None
    assert title_kind("update docs") is None


def test_mine_ready_and_screening(repo: Path) -> None:
    ready, screened = mine(repo, quota=1)
    assert len(ready) == 1
    assert ready[0]["kind"] == "bug"
    assert ready[0]["calibration"] == {"base": 1, "gold": 0}
    assert ready[0]["split"] == "holdout"
    statuses = [row["status"] for row in screened]
    assert "invalid" in statuses
    assert all(row["subject"] != "Merge branch x" for row in screened)


def test_freeze_manifest_and_idempotent(repo: Path, tmp_path: Path) -> None:
    out = tmp_path / "independent-plan-ext.json"
    manifest = freeze(out, {"boltons": repo}, quota=1)
    assert out.exists()
    assert manifest["selection"].startswith("public commit titles")
    assert len(manifest["items"]) == 2
    conditions = sorted(item["noise"] for item in manifest["items"])
    assert conditions == ["noisy", "relevant"]
    assert manifest["items"][0]["reference_status"] == "missing_human_label"
    assert manifest["items"][0]["case"]["split"] in ("dev", "holdout")
    again = freeze(out, {"boltons": repo}, quota=1)
    assert again == manifest
    with pytest.raises(DMSAError):
        freeze(out, {"boltons": repo}, quota=2)


def test_freeze_no_ready_raises(tmp_path: Path) -> None:
    empty = tmp_path / "humanize"
    empty.mkdir()
    _git(empty, "init")
    _git(empty, "config", "user.email", "t@example.com")
    _git(empty, "config", "user.name", "t")
    (empty / "readme.txt").write_text("x\n", encoding="utf-8")
    _commit(empty, "空仓无测试")
    with pytest.raises(DMSAError):
        freeze(tmp_path / "ext.json", {"humanize": empty})
