"""把批量单相位回执升级为双相位对照语料（revision=该提交判定，task=解决点判定）。

P0 第 10 项测量半程的前置：判别器只认「补丁前失败行 + 会话内通过事件」构成的证据——
失败判定行必须落在补丁前（``before_test`` span）且会话里存在通过事件（用来建卡），整条
会话全失败时该失败证据对判别器完全不可见。既有双相位回执（revision=该提交真实运行判定、
task=修复后真实运行判定）天然满足该结构；批量单相位回执不满足。

本模块把单相位批量回执升级成同口径双相位：revision 条目原样保留（该提交上的真实运行
判定行）；task 条目按 check 汇总各 check「解决点」的真实运行判定行——解决点 = 所属链上
该 check 最晚的 PASSED 提交（无通过态时退化为链末判定并如实标注）。每行判定都来自一次
真实 pytest 运行（v1 回执即真实运行记录），只做按 check 的摘取与拼装，不合成判定。
既有双相位回执原样复制，绝不覆盖、不删改既有结果。所有数字是本地代理指标。
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

from dmsa.errors import DMSAError
from dmsa.observability.logging import get_logger

LOG = get_logger(__name__)

STATE = re.compile(
    r"^(\S+\.py(?:::[\w.-]+)+(?:\[[^\]\r\n]*\])?)\s+(PASSED|FAILED)\s*$"
)

CAVEATS = (
    "revision 条目原样保留单相位批量回执正文（该提交上的真实 pytest 运行判定行 + 汇总行）",
    "task 条目按 check 摘取各 check 解决点（所属链上最晚 PASSED 提交）的真实运行判定行；"
    "不同 check 的判定行可能来自不同提交的真实运行，逐行可追溯到 resolution 映射",
    "链上全部成员均 FAILED 的 check 无通过态解决点，task 条目退化为链末提交的真实判定并"
    "在 resolution 映射标注 fallback",
    "既有双相位回执原样复制复用；单相位批量回执升级为双相位；两者都不覆盖、不删改",
    "official_score 恒为 null，全部数字为本地代理指标，不与任何公开榜单比较",
)


def states_of(content: str) -> dict[str, str]:
    """从回执正文解析 check→判定（与 v1 回执行格式 ``check STATE`` 对齐）。"""
    found: dict[str, str] = {}
    for line in content.splitlines():
        hit = STATE.match(line.strip())
        if hit:
            found[hit.group(1)] = hit.group(2)
    return found


def resolve_check(
    shas: list[str], states_by_sha: dict[str, dict[str, str]], check: str
) -> tuple[str, str, bool] | None:
    """取该 check 的解决点（最晚 PASSED 提交）；无通过态时退化链末判定。"""
    hits = [(sha, states_by_sha.get(sha, {}).get(check)) for sha in shas]
    known = [(sha, state) for sha, state in hits if state]
    if not known:
        return None
    for sha, state in reversed(known):
        if state == "PASSED":
            return sha, state, False
    sha, state = known[-1]
    return sha, state, True


def plan_upgrades(
    chains: list[dict[str, Any]], states_by_sha: dict[str, dict[str, str]]
) -> dict[str, dict[str, tuple[str, str, bool]]]:
    """按链结构算每个 (repo, check) 的 task 相位来源：check→(解决点 sha, 判定, fallback)。"""
    order: dict[str, int] = {}
    for chain in chains:
        for sha in chain["shas"]:
            order.setdefault(sha, len(order))
    per_check: dict[tuple[str, str], list[str]] = {}
    for chain in chains:
        for check in chain["checks"]:
            key = (chain["repo"], check)
            per_check[key] = list(
                dict.fromkeys([*per_check.get(key, []), *chain["shas"]])
            )
    resolutions: dict[str, dict[str, tuple[str, str, bool]]] = {}
    for (repo, check), shas in per_check.items():
        ordered = sorted(shas, key=lambda sha: order.get(sha, 1 << 30))
        found = resolve_check(ordered, states_by_sha, check)
        if found is not None:
            resolutions.setdefault(repo, {})[check] = found
    return resolutions


def upgrade_receipt(
    entries: list[dict[str, str]],
    task_lines: dict[str, tuple[str, str, bool]],
) -> list[dict[str, str]]:
    """单相位回执升级为双相位；task 正文按 check 拼装解决点判定行。"""
    if not entries or (len(entries) >= 2 and entries[1].get("phase") == "task"):
        return entries
    lines = [
        f"{check} {state}"
        for check, (sha, state, _fallback) in sorted(task_lines.items())
    ]
    if not lines:
        return entries
    task = {
        "phase": "task",
        "role": "tool",
        "content": "\n".join(lines) + "\r\n",
        "resolution_of": json.dumps(
            {check: [sha, fallback] for check, (sha, _s, fallback) in
             sorted(task_lines.items())},
            ensure_ascii=False,
        ),
    }
    return [entries[0], task]


def upgrade(lab: Path, manifest: Path, out: Path) -> dict[str, Any]:
    """按采集清单把回执缓存升级为双相位写入 out；绝不覆盖既有文件。"""
    payload = json.loads(manifest.read_text("utf8"))
    chains = payload["chains"]
    cache = lab / "historical-tests"
    states_by_sha: dict[str, dict[str, str]] = {}
    entries_by_sha: dict[tuple[str, str], list[dict[str, str]]] = {}
    for chain in chains:
        for sha in chain["shas"]:
            path = cache / chain["repo"] / f"{sha}.json"
            if not path.exists():
                continue
            key = (chain["repo"], sha)
            if key in entries_by_sha:
                continue
            entries = json.loads(path.read_text("utf8"))
            entries_by_sha[key] = entries
            states_by_sha[sha] = (
                states_of(str(entries[0].get("content", ""))) if entries else {}
            )
    resolutions = plan_upgrades(chains, states_by_sha)
    written: list[str] = []
    copied: list[str] = []
    for repo_dir in sorted(p for p in cache.iterdir() if p.is_dir()):
        repo = repo_dir.name
        for path in sorted(repo_dir.glob("*.json")):
            sha = path.stem
            target = out / repo / path.name
            if target.exists():
                raise DMSAError(f"refuse to overwrite {target}")
            entries = json.loads(path.read_text("utf8"))
            if (repo, sha) in entries_by_sha:
                rev_states = (
                    states_of(str(entries[0].get("content", ""))) if entries else {}
                )
                task_lines = {
                    check: found
                    for check, found in resolutions.get(repo, {}).items()
                    if check in rev_states
                }
                entries = upgrade_receipt(entries, task_lines)
                written.append(f"{repo}/{sha}.json")
            else:
                copied.append(f"{repo}/{sha}.json")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(
                json.dumps(entries, ensure_ascii=False), encoding="utf8"
            )
    return {
        "official_score": None,
        "metric_type": "本地代理指标（official_score: null，非官方评测成绩）",
        "purpose": "批量单相位回执升级为双相位对照语料（task 相位=解决点真实判定）",
        "requirement": "P0 第 10 项测量前提：判别器可见的相反对证据需要双相位结构",
        "basis": "v1 回执即真实 pytest 运行记录；升级只按 check 摘取真实判定行拼装",
        "chains": len(chains),
        "upgraded": sorted(written),
        "copied_verbatim": sorted(copied),
        "resolutions": {
            repo: {check: list(found) for check, found in sorted(by_check.items())}
            for repo, by_check in sorted(resolutions.items())
        },
        "caveats": list(CAVEATS),
    }


def main() -> None:
    """按命令行把回执缓存升级为双相位并写出清单。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lab", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    out = args.lab.resolve() / "historical-tests-v2"
    result = upgrade(args.lab.resolve(), args.manifest.resolve(), out)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
    )
    LOG.info(
        "two-phase receipts written",
        output=str(args.output),
        upgraded=len(result["upgraded"]),
        copied=len(result["copied_verbatim"]),
    )


if __name__ == "__main__":
    main()
