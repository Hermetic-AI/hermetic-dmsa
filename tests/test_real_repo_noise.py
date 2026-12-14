"""真实仓干扰挖矿与误导率测量的测试。"""

import subprocess
from pathlib import Path

import pytest

from benchmarks.coding.real_repo_mine import (
    _flipped,
    _window,
    functions,
    mine_flip,
    mine_homonym,
    mine_outdated,
)
from benchmarks.coding.real_repo_noise import run
from dmsa.errors import DMSAError


def _git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-C", str(repo), *args], check=True, capture_output=True
    )


@pytest.fixture
def lab(tmp_path: Path) -> Path:
    """构造含三类干扰素材的迷你 git 仓。"""
    repo = tmp_path / "sources" / "demo"
    repo.mkdir(parents=True)
    _git(repo, "init")
    _git(repo, "config", "user.email", "t@example.com")
    _git(repo, "config", "user.name", "t")
    (repo / "alpha.py").write_text("def make_key():\n    return 1\n", encoding="utf-8")
    (repo / "beta.py").write_text("def make_key():\n    return 2\n", encoding="utf-8")
    (repo / "handle.py").write_text(
        "def handle(x):\n    return x + 1\n", encoding="utf-8"
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "初始同名函数")
    (repo / "handle.py").write_text(
        "def handle(x):\n    return x + 2\n", encoding="utf-8"
    )
    _git(repo, "commit", "-am", "handle 更新")
    (repo / "retry.py").write_text(
        "def retry(n):\n    if n >= 0:\n        return n\n", encoding="utf-8"
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "retry 初始")
    (repo / "retry.py").write_text(
        "def retry(n):\n    if n < 0:\n        return n\n", encoding="utf-8"
    )
    _git(repo, "commit", "-am", "翻转重试条件")
    return tmp_path


def test_mine_three_kinds(lab: Path) -> None:
    repos = [lab / "sources" / "demo"]
    homonym = mine_homonym(repos, 4)
    assert len(homonym) == 1
    pair = homonym[0]
    assert pair["symbol"] == "make_key"
    assert pair["gold_path"] == "alpha.py"
    assert pair["noise_path"] == "beta.py"
    assert "alpha" in pair["query"]
    assert "return 1" in pair["gold_msg"]
    assert "return 2" in pair["noise_msg"]

    outdated = mine_outdated(repos, 4)
    assert len(outdated) == 2
    assert outdated[0]["symbol"] == "handle"
    assert "return x + 2" in outdated[0]["gold_msg"]
    assert "return x + 1" in outdated[0]["noise_msg"]
    assert outdated[1]["symbol"] == "retry"

    flip = mine_flip(repos, 4)
    assert len(flip) == 1
    assert "if n < 0:" in flip[0]["gold_msg"]
    assert "if n >= 0:" in flip[0]["noise_msg"]
    assert flip[0]["query"] == "翻转重试条件"


def test_run_report_shape(lab: Path) -> None:
    report = run(lab)
    assert report["official_score"] is None
    assert report["bench"] == "real-repo-noise"
    assert report["skipped_repos"] == {}
    assert report["repo_heads"] == {"demo": report["repo_heads"]["demo"]}
    expected = {"homonym": 1, "outdated": 2, "opposite_condition": 1}
    for kind, count in expected.items():
        assert report["kinds"][kind]["mined"] == count
        assert report["kinds"][kind]["pairs"] == count
    assert report["kinds"]["homonym"]["misleading_rate"] in (0.0, 1.0)


def test_empty_repo_no_pairs(tmp_path: Path) -> None:
    repo = tmp_path / "sources" / "empty"
    repo.mkdir(parents=True)
    _git(repo, "init")
    _git(repo, "config", "user.email", "t@example.com")
    _git(repo, "config", "user.name", "t")
    (repo / "readme.txt").write_text("x\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "空")
    (repo / "notes.txt").write_text("min >= 1\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "笔记")
    (repo / "notes.txt").write_text("min < 1\n", encoding="utf-8")
    _git(repo, "commit", "-am", "笔记翻转")
    broken = tmp_path / "sources" / "broken"
    broken.mkdir()
    _git(broken, "init")
    report = run(tmp_path)
    assert set(report["skipped_repos"]) == {"broken"}
    assert set(report["repo_heads"]) == {"empty"}
    for kind in ("homonym", "outdated", "opposite_condition"):
        assert report["kinds"][kind] == {
            "pairs": 0,
            "misleading_rate": None,
            "misleading_pairs": 0,
            "both_sides_missed": 0,
            "mined": 0,
        }


def test_missing_sources_raises(tmp_path: Path) -> None:
    with pytest.raises(DMSAError):
        run(tmp_path)


def test_flipped_operator() -> None:
    assert _flipped("if a <= b:") == "if a > b:"
    assert _flipped("while x != y:") == "while x == y:"
    assert _flipped("return value") is None
    assert functions("def f():\n    pass\nnot valid ==") == {}


def test_window_anchors_first_difference() -> None:
    head = "\n".join(["same"] * 200 + ["return new_value"] + ["same"] * 200)
    old = "\n".join(["same"] * 200 + ["return old_value"] + ["same"] * 200)
    window = _window(head, old)
    assert window is not None
    gold_cut, noise_cut = window
    assert "return new_value" in gold_cut
    assert "return old_value" in noise_cut
    assert len(gold_cut) <= 1500
    assert _window(head, head) is None
