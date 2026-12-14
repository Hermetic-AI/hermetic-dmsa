"""从公开仓 git 历史里挖「真实 revert / 二次修复」链，为对照语料批量采集定目标。

P0 第 10 项的采集半程：判别器对照语料需要「同一 check 在两个补丁下判定相反」的组，
真实来源是公开仓的 revert / 二次修复提交。本模块只做确定性的链挖掘（不跑测试、
不写文件）：给定按时间升序的提交序列与「某提交改动了哪些文件」的解析器，产出
``Chain``（原始提交 → revert → 后续二次修复，最多 3 个）与候选 check 集合。

revert 的识别顺序：提交体 ``This reverts commit <sha>``（git revert 默认落款）→
主题 ``Revert "<原主题>"`` 引号回溯同主题提交 → 兜底只用 revert 自身。
"""

from __future__ import annotations

import ast
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass

REVERT_PREFIX = "Revert "
MERGE_PREFIX = "Merge "
REVERTS_COMMIT = re.compile(r"This reverts commit ([0-9a-f]{7,40})\.?")
QUOTED_SUBJECT = re.compile(r'^Revert\s+"(.+)"\s*$')
TEST_DEF = re.compile(r"^\s*(?:async\s+)?def\s+(test_\w+)\s*\(", re.M)
MAX_REFIXES = 3
MAX_ORIGINALS = 1


@dataclass(frozen=True)
class Commit:
    """一条 git 提交（主题、正文与改动文件可后补）。"""

    sha: str
    subject: str
    body: str = ""


@dataclass(frozen=True)
class Chain:
    """一条 revert / 二次修复链：original → revert → re-fixes（时间升序）。"""

    repo: str
    revert_sha: str
    original_sha: str | None
    shas: tuple[str, ...]
    test_files: tuple[str, ...]


def is_revert(commit: Commit) -> bool:
    """主题以 Revert 开头或正文带 git revert 落款即视为 revert 提交。"""
    return commit.subject.startswith(REVERT_PREFIX) or bool(
        REVERTS_COMMIT.search(commit.body)
    )


def _original_of(commit: Commit, by_subject: dict[str, str]) -> str | None:
    """按落款 sha → 引号主题回溯，解析被 revert 的原始提交。"""
    marked = REVERTS_COMMIT.search(commit.body)
    if marked:
        return marked.group(1)
    quoted = QUOTED_SUBJECT.match(commit.subject)
    if quoted:
        return by_subject.get(quoted.group(1))
    return None


def _is_test(path: str) -> bool:
    """只把 py 测试文件当作 check 载体。"""
    return path.endswith(".py") and (
        "/test" in path or path.startswith("test") or "\\test" in path
    )


def find_chains(
    repo: str,
    commits: Sequence[Commit],
    files_of: Callable[[str], Sequence[str] | None],
) -> list[Chain]:
    """按时间升序扫提交，挖 revert 链并追加最多 MAX_REFIXES 个二次修复。"""
    by_subject: dict[str, str] = {}
    for commit in commits:
        by_subject.setdefault(commit.subject, commit.sha)
    chains: list[Chain] = []
    for index, commit in enumerate(commits):
        if not is_revert(commit):
            continue
        original = _original_of(commit, by_subject)
        touched = [p for p in (files_of(commit.sha) or ()) if _is_test(p)]
        if original:
            touched += [p for p in (files_of(original) or ()) if _is_test(p)]
        shared = tuple(sorted(set(touched)))
        if not shared:
            continue
        refixes: list[str] = []
        for later in commits[index + 1 :]:
            if later.subject.startswith(MERGE_PREFIX):
                continue
            names = set(files_of(later.sha) or ())
            if names & set(shared):
                refixes.append(later.sha)
                if len(refixes) >= MAX_REFIXES:
                    break
        shas = tuple(dict.fromkeys(filter(None, (original, commit.sha, *refixes))))
        if len(shas) < 2:
            continue
        chains.append(
            Chain(
                repo=repo,
                revert_sha=commit.sha,
                original_sha=original if original in shas else None,
                shas=shas,
                test_files=shared,
            )
        )
    return sorted(chains, key=lambda chain: chain.revert_sha)


def checks_in_source(text: str) -> tuple[str, ...]:
    """从测试源码提取 nodeid 片段（模块级与类级），解析失败退回正则。"""
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return tuple(sorted(set(TEST_DEF.findall(text))))
    found: list[str] = []
    for node in tree.body:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            if node.name.startswith("test_"):
                found.append(node.name)
        elif isinstance(node, ast.ClassDef):
            for child in node.body:
                if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef) and (
                    child.name.startswith("test_")
                ):
                    found.append(f"{node.name}::{child.name}")
    return tuple(sorted(set(found)))


def select_checks(
    chain: Chain,
    blob_of: Callable[[str, str], str | None],
) -> tuple[str, ...]:
    """挑出链内 ≥2 个提交都存在的 check（nodeid = 文件::[类::]函数）。"""
    counts: dict[str, int] = {}
    for sha in chain.shas:
        for path in chain.test_files:
            blob = blob_of(sha, path)
            if blob is None:
                continue
            for name in checks_in_source(blob):
                counts[f"{path}::{name}"] = counts.get(f"{path}::{name}", 0) + 1
    return tuple(sorted(name for name, times in counts.items() if times >= 2))
