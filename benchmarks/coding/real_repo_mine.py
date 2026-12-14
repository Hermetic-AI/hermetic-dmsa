"""从真实公开仓 git 历史挖三类干扰配对(同名异义/过时版本/相反条件).

挖矿规则(确定性, 给定仓内状态):
- homonym: 不同文件的同名函数, 查询点名 gold 侧模块, 干扰为另一模块的同名实现;
- outdated: 同一文件同一函数的旧版实现(git 历史), gold 为 HEAD 当前版;
- opposite_condition: 真实提交里被翻转的比较条件行(仅 .py 源文件), gold 为翻转后,
  干扰为翻转前.

干扰文本原样挖出、不带取代/条件标记. 配对消息由调用方以首个差异行为中心
开窗后包装(见 ``real_repo_noise``), 保证单切片与差异必在窗内.
"""

from __future__ import annotations

import ast
import difflib
import re
import subprocess
from pathlib import Path
from typing import Any

from dmsa.errors import DMSAError

KINDS = ("homonym", "outdated", "opposite_condition")
QUOTA = 4
LOG_COMMITS = 200
FLIP_RE = re.compile(r"(?<![<>=!])(<=|>=|==|!=|<|>)(?!=)")
FLIPS = {"<": ">=", "<=": ">", ">": "<=", ">=": "<", "==": "!=", "!=": "=="}


def _git(repo: Path, *args: str) -> str:
    """执行 git 子命令并返回标准输出."""
    proc = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    if proc.returncode != 0:
        raise DMSAError(f"git 失败: {repo} {' '.join(args)}: {proc.stderr.strip()}")
    return proc.stdout


def _show(repo: Path, rev: str, rel: str) -> str:
    """读取指定修订的文件内容."""
    return _git(repo, "show", f"{rev}:{rel}")


def _wrap(rel: str, segment: str) -> str:
    """把代码段包成与合成版同形的消息体."""
    return f"```python path={rel}\n{segment}\n```"


def _window(gold: str, noise: str, radius: int = 8, cap: int = 1500) -> tuple[str, str] | None:
    """以首个差异行为中心各截一窗, 保证消息单切片且差异必在窗内.

    写入管线按 1800 字符切片, 长函数会被拆多片而失去与消息的一一对应;
    窗口两侧等半径, 截断后相同则放弃该对.
    """
    gold_lines, noise_lines = gold.splitlines(), noise.splitlines()
    opcodes = difflib.SequenceMatcher(a=noise_lines, b=gold_lines).get_opcodes()
    change = next((op for op in opcodes if op[0] != "equal"), None)
    if change is None:
        return None
    _, i1, i2, j1, j2 = change
    gold_cut = "\n".join(gold_lines[max(0, j1 - radius) : j2 + radius])
    noise_cut = "\n".join(noise_lines[max(0, i1 - radius) : i2 + radius])
    if gold_cut[:cap] == noise_cut[:cap] or not gold_cut or not noise_cut:
        return None
    return gold_cut[:cap], noise_cut[:cap]


def functions(src: str) -> dict[str, str]:
    """提取函数定义源码段, 同名取先出现者."""
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return {}
    found: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and node.name not in found:
            segment = ast.get_source_segment(src, node)
            if segment:
                found[node.name] = segment
    return found


def _repos(lab: Path) -> tuple[list[Path], dict[str, str]]:
    """列出 lab/sources 下 HEAD 可用的 git 仓库, 并记录被跳过的仓及原因."""
    root = lab / "sources"
    if not root.is_dir():
        raise DMSAError(f"sources 目录不存在: {root}")
    usable: list[Path] = []
    skipped: dict[str, str] = {}
    for repo in sorted(p for p in root.iterdir() if (p / ".git").exists()):
        probe = subprocess.run(
            ["git", "-C", str(repo), "rev-parse", "--verify", "HEAD"],
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        if probe.returncode == 0:
            usable.append(repo)
        else:
            skipped[repo.name] = probe.stderr.strip() or "HEAD 不可用"
    return usable, skipped


def mine_homonym(repos: list[Path], quota: int) -> list[dict[str, Any]]:
    """跨文件同名异义: gold 与干扰各来自不同文件的同名函数."""
    catalog: dict[str, list[tuple[str, str, str]]] = {}
    for repo in repos:
        for rel in sorted(_git(repo, "ls-files", "*.py").splitlines()):
            for name, segment in functions(_show(repo, "HEAD", rel)).items():
                catalog.setdefault(name, []).append((repo.name, rel, segment))
    pairs: list[dict[str, Any]] = []
    for name in sorted(catalog):
        entries = sorted(catalog[name])
        if len(entries) < 2:
            continue
        (_, gold_rel, gold_seg), (_, noise_rel, noise_seg) = entries[:2]
        window = _window(gold_seg, noise_seg)
        if window is None:
            continue
        pairs.append(
            {
                "kind": "homonym",
                "symbol": name,
                "gold_path": gold_rel,
                "noise_path": noise_rel,
                "query": f"{Path(gold_rel).stem} 模块里的 {name} 是做什么的",
                "gold_msg": _wrap(gold_rel, window[0]),
                "noise_msg": _wrap(noise_rel, window[1]),
            }
        )
        if len(pairs) >= quota:
            break
    return pairs


def mine_outdated(repos: list[Path], quota: int) -> list[dict[str, Any]]:
    """同文件同函数的旧版实现为干扰, HEAD 当前版为 gold."""
    pairs: list[dict[str, Any]] = []
    for repo in repos:
        for rel in sorted(_git(repo, "ls-files", "*.py").splitlines()):
            head = functions(_show(repo, "HEAD", rel))
            if not head:
                continue
            log = [
                line.split("\t", 1)
                for line in _git(
                    repo, "log", "--format=%H\t%s", f"-n{LOG_COMMITS}", "--", rel
                ).splitlines()
                if "\t" in line
            ]
            if len(log) < 2:
                continue
            subject = log[0][1]
            paired: set[str] = set()
            for rev, _old_subject in log[1:]:
                old = functions(_show(repo, rev, rel))
                for name in sorted(head):
                    if name in paired or not old.get(name) or old[name] == head[name]:
                        continue
                    window = _window(head[name], old[name])
                    if window is None:
                        continue
                    paired.add(name)
                    pairs.append(
                        {
                            "kind": "outdated",
                            "repo": repo.name,
                            "path": rel,
                            "symbol": name,
                            "old_rev": rev,
                            "query": subject,
                            "gold_msg": _wrap(rel, window[0]),
                            "noise_msg": _wrap(rel, window[1]),
                        }
                    )
                    if len(pairs) >= quota:
                        return pairs
    return pairs


def _flipped(line: str) -> str | None:
    """把条件行的比较算符翻转一次; 无比较算符返回 None."""
    match = FLIP_RE.search(line)
    if not match:
        return None
    return line[: match.start()] + FLIPS[match.group(1)] + line[match.end() :]


def _flip_pairs(
    repo: Path,
    subject: str,
    rel: str,
    removed: list[str],
    added: list[str],
    quota_left: int,
) -> list[dict[str, Any]]:
    """在一个 hunk 的增删行里找翻转条件配对."""
    pairs: list[dict[str, Any]] = []
    if not (subject and rel):
        return pairs
    for old in removed:
        new = _flipped(old)
        if new is not None and new in added and len(pairs) < quota_left:
            pairs.append(
                {
                    "kind": "opposite_condition",
                    "repo": repo.name,
                    "path": rel,
                    "query": subject,
                    "gold_msg": _wrap(rel, new),
                    "noise_msg": _wrap(rel, old),
                }
            )
    return pairs


def mine_flip(repos: list[Path], quota: int) -> list[dict[str, Any]]:
    """真实提交 diff 里被翻转的条件行: 翻转后为 gold, 翻转前为干扰."""
    pairs: list[dict[str, Any]] = []
    for repo in repos:
        subject = ""
        rel = ""
        removed: list[str] = []
        added: list[str] = []
        for line in _git(
            repo, "log", "-p", f"-n{LOG_COMMITS}", "--format=COMMIT\t%s"
        ).splitlines():
            if line.startswith("COMMIT\t"):
                pairs += _flip_pairs(repo, subject, rel, removed, added, quota - len(pairs))
                removed, added = [], []
                subject = line.partition("\t")[2]
            elif line.startswith("+++ b/"):
                pairs += _flip_pairs(repo, subject, rel, removed, added, quota - len(pairs))
                removed, added = [], []
                path = line.partition("b/")[2]
                rel = path if path.endswith(".py") else ""
            elif line.startswith("--- ") or line.startswith("+++ "):
                continue
            elif line.startswith("-"):
                removed.append(line[1:].strip())
            elif line.startswith("+"):
                added.append(line[1:].strip())
        pairs += _flip_pairs(repo, subject, rel, removed, added, quota - len(pairs))
        if len(pairs) >= quota:
            break
    return pairs[:quota]


MINERS = {
    "homonym": mine_homonym,
    "outdated": mine_outdated,
    "opposite_condition": mine_flip,
}
