"""登记表用途检查与父版本补齐的测试（goal 提示词 P0-B / P0-C 第 5 步）.

两种口径方向相反: 盲验口径拦「已查看」, 开发口径拦「保留题候选」与「未登记」。
冒烟时曾发现开发题在盲验口径下被提前放行, 这里用回归测试锁住。
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from benchmarks.coding.registry_check import check_registry
from benchmarks.coding.registry_parents import checkout_of, fill, parent_revision
from benchmarks.coding.task_registry import TaskRecord, TaskRegistry
from dmsa.errors import DMSAError


def record(repo: str, task: str, purpose: str, **extra: object) -> TaskRecord:
    """一条最小登记记录。"""
    fields = {
        "repo_family": repo,
        "repo": repo,
        "task_id": task,
        "parent_revision": "",
        "target_revision": task,
        "question_family": "q",
        "patch_digest": "d",
        "purpose": purpose,
    }
    return TaskRecord(**{**fields, **extra})  # type: ignore[arg-type]


def registry(path: Path, *records: TaskRecord) -> Path:
    """落一份登记表。"""
    TaskRegistry(path).register(records)
    return path


def plan(*tasks: str, repo: str = "demo") -> dict:
    """一份只含题号的计划。"""
    return {"items": [{"case": {"repo": repo, "task": task}} for task in tasks]}


def test_development_purpose_allows_dev_tasks_viewed_or_not(tmp_path: Path) -> None:
    """正常路径: 开发口径放行开发题（看不看过都行）与已永久降级的题。"""
    path = registry(
        tmp_path / "r.json",
        record("demo", "t-dev", "development", first_result_at="2026-12-08"),
        record("demo", "t-fresh", "development"),
        record("demo", "t-demoted", "development", demoted_reason="tuned"),
    )
    result = check_registry(plan("t-dev", "t-fresh", "t-demoted"), path, purpose="development")
    assert result["status"] == "pass"
    assert "development" in result["detail"]


def test_development_purpose_blocks_holdout_candidates(tmp_path: Path) -> None:
    """异常路径: 未查看的保留题候选不得用于调参 —— 哪怕从没看过结果。"""
    path = registry(tmp_path / "r.json", record("demo", "t-hold", "holdout-candidate"))
    result = check_registry(plan("t-hold"), path, purpose="development")
    assert result["status"] == "fail"
    assert "保留题" in result["detail"]


def test_development_purpose_blocks_unregistered_tasks(tmp_path: Path) -> None:
    """异常路径: 登记表是权威清单, 未登记的题在开发口径下同样拦下。"""
    path = registry(tmp_path / "r.json", record("demo", "t-dev", "development"))
    result = check_registry(plan("t-ghost"), path, purpose="development")
    assert result["status"] == "fail"
    assert "未登记" in result["detail"]


def test_blind_purpose_blocks_viewed_development_tasks(tmp_path: Path) -> None:
    """回归: 盲验口径下开发题不例外, 看过结果就不再是首次盲验。"""
    path = registry(
        tmp_path / "r.json", record("demo", "t-dev", "development", first_result_at="2026-12-08")
    )
    assert check_registry(plan("t-dev"), path)["status"] == "fail"
    fresh = registry(tmp_path / "r2.json", record("demo", "t-dev", "development"))
    assert check_registry(plan("t-dev"), fresh)["status"] == "pass"


def test_blind_purpose_counts_unregistered_as_unknown_not_violation(tmp_path: Path) -> None:
    """边界条件: 盲验口径下未登记的题只计数提示, 不算违规。"""
    path = registry(tmp_path / "r.json")
    result = check_registry(plan("t-ghost"), path)
    assert result["status"] == "pass"
    assert "1 道未在登记表" in result["detail"]


def test_missing_inputs_and_unknown_purpose(tmp_path: Path) -> None:
    """边界 / 异常: 缺计划或登记表记 not_applicable; 未知口径直接拒绝。"""
    assert check_registry(None, None)["status"] == "not_applicable"
    assert check_registry(plan("t"), tmp_path / "missing.json")["status"] == "not_applicable"
    with pytest.raises(ValueError, match="unknown registry check purpose"):
        check_registry(plan("t"), tmp_path / "x.json", purpose="sometimes")


def git(repo: Path, *args: str) -> str:
    """在临时仓库里跑一条 git 命令。"""
    run = subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
        check=True,
        capture_output=True,
        text=True,
    )
    return run.stdout.strip()


def repo_with_two_commits(root: Path) -> tuple[Path, str, str]:
    """建一个两次提交的仓库, 返回 (路径, 父提交, 目标提交)。"""
    repo = root / "sources" / "demo"
    repo.mkdir(parents=True)
    git(repo, "init")
    (repo / "a.py").write_text("x = 1\n", encoding="utf8")
    git(repo, "add", "a.py")
    git(repo, "commit", "-m", "one")
    parent = git(repo, "rev-parse", "HEAD")
    (repo / "a.py").write_text("x = 2\n", encoding="utf8")
    git(repo, "commit", "-am", "two")
    return repo, parent, git(repo, "rev-parse", "HEAD")


def test_fill_only_touches_empty_parent_revisions(tmp_path: Path) -> None:
    """正常路径: 空值按 git 补齐; 已有值的不改写; 缺检出的仓保持为空。"""
    _, parent, target = repo_with_two_commits(tmp_path / "lab")
    path = registry(
        tmp_path / "r.json",
        record("demo", target, "development"),
        record("ghost", "g" * 40, "development"),
    )
    report = fill(path, [tmp_path / "lab"])
    assert report["filled"] == [f"demo/{target[:7]}"]
    assert report["not_filled"] == ["ghost/ggggggg checkout_missing"]
    assert TaskRegistry(path).get("demo", target).parent_revision == parent


def test_fill_reports_mismatch_without_overwriting(tmp_path: Path) -> None:
    """异常路径: 登记表里的父版本与 git 不一致时单列 mismatch, 不改写。"""
    _, _, target = repo_with_two_commits(tmp_path / "lab")
    path = registry(
        tmp_path / "r.json", record("demo", target, "development", parent_revision=target)
    )
    report = fill(path, [tmp_path / "lab"])
    assert len(report["mismatch"]) == 1
    assert report["filled"] == []
    assert TaskRegistry(path).get("demo", target).parent_revision == target


def test_parent_revision_errors_for_unknown_commit(tmp_path: Path) -> None:
    """边界条件: 目标提交不存在时报错, 不留空猜测; 找不到检出返回 None。"""
    repo, parent, _ = repo_with_two_commits(tmp_path / "lab")
    assert parent_revision(repo, "HEAD") == parent
    assert checkout_of([tmp_path / "nowhere"], "demo") is None
    with pytest.raises(DMSAError, match="git rev-parse failed"):
        parent_revision(repo, "0" * 40)
