"""真实 pytest 回执的运行与格式化层：git 历史读取、临时 worktree 执行、回执拼装。

被 ``contrast_collect`` 调用：在临时 worktree 里逐 sha 真实运行候选 check，把 pytest
输出原文按既有回执约定（check 判定行 + 汇总行，单 ``revision`` 相位）格式化。判定
口径与 ``dmsa.memory.coding.extraction.line_verdict`` 对齐：XFAIL 记 FAILED、XPASS
记 PASSED、纯 SKIPPED 的 check 不入回执。
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from benchmarks.coding.contrast_chains import Commit
from dmsa.errors import DMSAError

RECORD = "\x1e"
FIELD = "\x1f"
VRESULT = re.compile(
    r"^(\S+\.py(?:::[\w.-]+)+(?:\[[^\]\r\n]*\])?)\s+(PASSED|FAILED|ERROR|SKIPPED|XFAIL|XPASS)\b"
)
SUMMARY = re.compile(r"^\d+ .*(?:passed|failed|error).*$", re.M)
MARK = "COMMIT "


def parse_log(text: str) -> list[Commit]:
    """解析 ``git log --format=%H%x09%s%x1f%b%x1e`` 输出为提交序列。"""
    commits: list[Commit] = []
    for record in text.split(RECORD):
        record = record.strip("\n")
        if not record:
            continue
        head, _, body = record.partition(FIELD)
        sha, _, subject = head.partition("\t")
        commits.append(Commit(sha.strip(), subject.strip(), body.strip()))
    return commits


def parse_files(text: str) -> dict[str, tuple[str, ...]]:
    """解析 ``git log --name-only --format='COMMIT %H'`` 输出为 sha→文件映射。"""
    mapping: dict[str, tuple[str, ...]] = {}
    sha: str | None = None
    names: list[str] = []
    for line in text.splitlines():
        if line.startswith(MARK):
            if sha:
                mapping[sha] = tuple(names)
            sha, names = line[len(MARK) :].strip(), []
        elif line.strip() and sha:
            names.append(line.strip())
    if sha:
        mapping[sha] = tuple(names)
    return mapping


def check_states(output: str, checks: list[str]) -> dict[str, str]:
    """从 pytest -v 输出聚合每个 check 的判定（任一参数失败即 FAILED）。"""
    marks = {name: set() for name in checks}
    for line in output.splitlines():
        hit = VRESULT.match(line.strip())
        if not hit:
            continue
        nodeid, state = hit.groups()
        for name in checks:
            if nodeid == name or nodeid.startswith(name + "["):
                marks[name].add(state)
    result: dict[str, str] = {}
    for name, states in marks.items():
        if not states or states <= {"SKIPPED"}:
            continue
        if states & {"FAILED", "ERROR", "XFAIL"}:
            result[name] = "FAILED"
        else:
            result[name] = "PASSED"
    return result


def receipt_content(states: dict[str, str], output: str) -> str:
    """拼装回执正文：逐 check 判定行 + 真实 pytest 汇总行。"""
    lines = [f"{name} {state}" for name, state in sorted(states.items())]
    found = SUMMARY.findall(output)
    if found:
        lines.append(found[-1].strip())
    return "\n".join(lines) + "\r\n"


def receipt_entries(content: str) -> list[dict[str, str]]:
    """按既有回执约定构造单 revision 相位条目。"""
    return [{"phase": "revision", "role": "tool", "content": content}]


def _git(repo: Path, *args: str) -> str:
    run = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        encoding="utf8",
        errors="replace",
    )
    if run.returncode != 0:
        raise DMSAError(f"git {' '.join(args)} failed in {repo}: {run.stderr[:200]}")
    return run.stdout


def history(repo: Path) -> tuple[list[Commit], dict[str, tuple[str, ...]]]:
    """一次性读取提交序列（时间升序）与 sha→改动文件映射。"""
    commits = parse_log(_git(repo, "log", "--format=%H%x09%s%x1f%b%x1e"))
    commits.reverse()
    files = parse_files(_git(repo, "log", "--name-only", "--format=" + MARK + "%H"))
    return commits, files


def _pythonpath(worktree: Path, repo: str) -> Path:
    """探测 src 布局或平铺布局的包根目录。"""
    name = repo.replace("-", "_")
    for candidate in (worktree / "src" / name, worktree / name):
        if candidate.is_dir():
            return candidate.parent
    return worktree


def blob_of(repo_dir: Path, sha: str, path: str) -> str | None:
    """读取某提交某文件的原文；不存在返回 None。"""
    run = subprocess.run(
        ["git", "-C", str(repo_dir), "show", f"{sha}:{path}"],
        capture_output=True,
        text=True,
        encoding="utf8",
        errors="replace",
    )
    return run.stdout if run.returncode == 0 else None


def _exists(repo_dir: Path, sha: str, path: str) -> bool:
    """某提交里该路径是否存在（不读内容）。"""
    run = subprocess.run(
        ["git", "-C", str(repo_dir), "cat-file", "-e", f"{sha}:{path}"],
        capture_output=True,
    )
    return run.returncode == 0


def run_shas(
    repo_dir: Path,
    shas: list[str],
    checks: list[str],
    python: str,
    timeout: int,
) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]]]:
    """逐 sha 在临时 worktree 真实运行候选 check，返回判定、原文与错误列表。"""
    by_file: dict[str, list[str]] = {}
    for name in checks:
        by_file.setdefault(name.split("::")[0], []).append(name)
    results: dict[str, dict[str, Any]] = {}
    errors: list[dict[str, Any]] = []
    for sha in shas:
        runnable = {p: n for p, n in by_file.items() if _exists(repo_dir, sha, p)}
        if not runnable:
            errors.append({"sha": sha, "file": "-", "error": "no test file at sha"})
            continue
        with tempfile.TemporaryDirectory(prefix="contrast-wt-") as tmp:
            worktree = Path(tmp) / "wt"
            _git(repo_dir, "worktree", "add", "--detach", str(worktree), sha)
            try:
                env = dict(os.environ, PYTHONPATH=str(_pythonpath(worktree, repo_dir.name)))
                for path, names in sorted(runnable.items()):
                    try:
                        run = subprocess.run(
                            [python, "-m", "pytest", path, "-v", "--tb=no",
                             "--no-header", "-p", "no:cacheprovider"],
                            capture_output=True,
                            text=True,
                            encoding="utf8",
                            errors="replace",
                            cwd=str(worktree),
                            env=env,
                            timeout=timeout,
                        )
                    except subprocess.TimeoutExpired:
                        errors.append({"sha": sha, "file": path, "error": "timeout"})
                        continue
                    output = run.stdout + run.stderr
                    merged = check_states(output, names)
                    if not merged:
                        errors.append(
                            {"sha": sha, "file": path,
                             "error": f"no verdicts exit={run.returncode}"}
                        )
                        continue
                    record = results.setdefault(sha, {"states": {}, "output": ""})
                    record["states"].update(merged)
                    record["output"] += output
            finally:
                _git(repo_dir, "worktree", "remove", "--force", str(worktree))
                _git(repo_dir, "worktree", "prune")
                shutil.rmtree(worktree, ignore_errors=True)
    return results, errors


def write_receipt(target: Path, content: str) -> None:
    """按既有回执 JSON 约定写新回执文件（不覆盖既有文件）。"""
    if target.exists():
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(receipt_entries(content), ensure_ascii=False),
        encoding="utf8",
    )
