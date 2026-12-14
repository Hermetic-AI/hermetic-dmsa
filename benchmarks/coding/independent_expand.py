"""按公开提交标题扩样独立确认集任务并冻结为 ext 计划.

选题规则(确定性, 先于任何解题器输出): 反向时间序扫描触碰 ``tests/`` 的提交,
按公开提交标题匹配 bug / feature 两类模式, 每仓每类取前 K 个; 候选逐个经
``public_cases.candidate`` + ``verify`` 校准(仅保留 base 失败、gold 通过的
ready 项), 未过校准的如实计入 screening 清单. dev/holdout 按仓固定分配,
仓间零重叠. 既有冻结计划文件不改写, 只新增 ext 计划.

用法::

    python -m benchmarks.coding.independent_expand \
        --repo boltons=PATH/TO/boltons --repo tenacity=PATH/TO/tenacity \
        --quota 3 --out LAB/independent-plan-ext.json
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
from pathlib import Path
from typing import Any

from benchmarks.coding.public_cases import candidate, verify
from benchmarks.coding.public_history import history
from benchmarks.coding.public_replay import digest
from benchmarks.coding.source_read_trials import write
from dmsa.errors import DMSAError

BUG_TITLE = re.compile(r"(?i)\b(fix|bug|regress|repair)")
FEATURE_TITLE = re.compile(r"(?i)\b(add|support|introduc|implement|extend)")
EXCLUDE_TITLE = re.compile(r"(?i)^(merge|release|bump|prepar)")
LOG_LIMIT = 400
QUOTA = 3

# 按仓固定 dev/holdout 归属, 选择先于任何解题器输出; 与既有 3 仓互补.
SPLIT = {
    "boltons": "dev",
    "toolz": "dev",
    "blinker": "dev",
    "jmespath": "dev",
    "humanize": "holdout",
    "tenacity": "holdout",
    "sortedcontainers": "holdout",
    "bidict": "holdout",
    "cachetools": "holdout",
}
SELECTION = (
    "public commit titles (fix/feature patterns, reverse-chronological)"
    " before any solver output"
)
MODEL = "768323a705a0f33cd38def5caecee770759987902659a3fb948458ce163a62fa"


def _git(repo: Path, *args: str) -> str:
    """执行 git 子命令并返回文本输出."""
    return subprocess.check_output(["git", *args], cwd=repo).decode("utf8")


def title_kind(subject: str) -> str | None:
    """按公开提交标题判定 bug / feature / 不选."""
    if EXCLUDE_TITLE.search(subject):
        return None
    if BUG_TITLE.search(subject):
        return "bug"
    if FEATURE_TITLE.search(subject):
        return "feature"
    return None


def _titles(repo: Path) -> list[tuple[str, str]]:
    """触碰 tests/ 的提交, 反向时间序."""
    out = _git(repo, "log", "--format=%H\t%s", f"-n{LOG_LIMIT}", "--", "tests/")
    rows = []
    for line in out.splitlines():
        rev, sep, subject = line.partition("\t")
        if sep:
            rows.append((rev, subject))
    return rows


def mine(
    repo: Path, quota: int = QUOTA
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """按标题筛候选并校准; 返回 (ready 任务, screening 清单)."""
    ready: list[dict[str, Any]] = []
    screened: list[dict[str, Any]] = []
    counts = {"bug": 0, "feature": 0}
    for rev, subject in _titles(repo):
        kind = title_kind(subject)
        if kind is None or counts[kind] >= quota:
            continue
        try:
            case = candidate(repo, rev, kind)
            check = verify(repo, case)
            status = check["status"]
        except (OSError, subprocess.SubprocessError, SyntaxError, ValueError, UnicodeError) as exc:
            case, status = {"repo": repo.name, "kind": kind}, f"infra: {type(exc).__name__}"
        screened.append({"rev": rev, "subject": subject, "kind": kind, "status": status})
        if isinstance(status, str) and status == "ready":
            counts[kind] += 1
            ready.append({**case, "calibration": {"base": check["base"], "gold": check["gold"]}})
        if all(counts[k] >= quota for k in counts):
            break
    return ready, screened


def freeze(
    out: Path,
    repos: dict[str, Path],
    *,
    quota: int = QUOTA,
) -> dict[str, Any]:
    """挖各仓任务、核对历史、冻结 ext 计划; 已存在且不同时拒绝覆盖."""
    tasks: list[dict[str, Any]] = []
    screening: list[dict[str, Any]] = []
    heads: dict[str, str] = {}
    for name in sorted(repos):
        repo = repos[name]
        if name not in SPLIT:
            raise DMSAError(f"repo 未预设 dev/holdout 归属: {name}")
        heads[name] = _git(repo, "rev-parse", "HEAD").strip()
        ready, screened = mine(repo, quota)
        tasks.extend(ready)
        screening.extend(screened)
    if not tasks:
        raise DMSAError("扩样未挖到任何通过校准的任务")
    items = []
    for case in sorted(tasks, key=lambda c: (c["repo"], c["task"])):
        case = {**case, "split": SPLIT[case["repo"]]}
        good, noise = history(repos[case["repo"]], case["revision"], case["query"])
        if not good or not noise:
            raise DMSAError(f"history unavailable: {case['repo']}/{case['task'][:7]}")
        for condition in ("relevant", "noisy"):
            turns = sorted(
                good + (noise if condition == "noisy" else []), key=lambda t: -t["order"]
            )
            items.append(
                {
                    "case": case,
                    "noise": condition,
                    "history": turns,
                    "history_hash": digest(turns),
                    "reference_status": "missing_human_label",
                    "calibration": case["calibration"],
                }
            )
    manifest = {
        "items": items,
        "memory_token_budget": 256,
        "output_token_budget": 512,
        "model": MODEL,
        "selection": SELECTION,
        "quota_per_kind_per_repo": quota,
        "repo_heads": heads,
        "screening": screening,
    }
    if out.exists():
        if json.loads(out.read_bytes()) != manifest:
            raise DMSAError("existing frozen plan differs")
        return manifest
    write(out, manifest)
    return manifest


def main(argv: list[str] | None = None) -> int:
    """解析 NAME=PATH 仓列表并冻结 ext 计划。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", action="append", required=True, metavar="NAME=PATH")
    parser.add_argument("--quota", type=int, default=QUOTA)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    repos: dict[str, Path] = {}
    for spec in args.repo:
        name, sep, raw = spec.partition("=")
        if not sep or not name or not raw:
            raise DMSAError(f"--repo 需要 NAME=PATH: {spec}")
        repos[name] = Path(raw).resolve()
    manifest = freeze(args.out.resolve(), repos, quota=args.quota)
    counts: dict[str, int] = {}
    for item in manifest["items"]:
        key = f"{item['case']['split']}/{item['case']['kind']}"
        counts[key] = counts.get(key, 0) + 1
    summary = {"items": len(manifest["items"]), "by_slice": counts}
    print(json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
