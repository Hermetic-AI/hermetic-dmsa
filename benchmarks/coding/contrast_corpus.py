"""从公开仓真实修复 / 回滚 / 二次修复历史里筛「同一 check 在两个补丁下判定相反」对照语料。

P0 第 10 项：判别器（``dmsa.memory.kernel.selector.discriminate``）产出诊断笔记的前提是同一个
``(check, phase)`` 组里存在「两个补丁、两种判定」的成员对；冻结语料上 ``groups_two_states=0``，
四臂消融无从谈起。本模块从 ``historical-tests`` 回执缓存里筛同一 check 在多个真实提交的同一相位
下判定相反的组（例如 packaging 的 fix → revert → 二次修复），按真实回执原文拼装消息、走完整
``mem.add`` 写路径后测量 ``groups_contrast_available`` 与 ``notes>0`` 次数 / ``triggered`` 次数。

真实证据是回执行原文与 git 提交身份；拼装仅限消息顺序与补丁围栏封装，回滚 / 二次修复语义以
git 提交主题为证。所有数字是本地代理指标（official_score 恒为 null）。
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import tempfile
from pathlib import Path, PurePosixPath
from typing import Any

from benchmarks.coding.contrast_availability import measure
from benchmarks.coding.contrast_mining import ContrastGroup, focus, mine
from benchmarks.coding.diagnostic_trace import trace_selector
from dmsa.errors import DMSAError
from dmsa.memory import CodingMemory, SearchPolicy, SourceMessage
from dmsa.memory.adapters.code import match_rank
from dmsa.memory.kernel import selector
from dmsa.observability.logging import get_logger
from dmsa.observability.metrics import get_registry

LOG = get_logger(__name__)

GIT_DIFF = re.compile(r"^diff --git a/(\S+) b/(\S+)$", re.M)
MAX_BODY = 1500

CAVEATS = (
    "判定行与提交身份取自公开仓真实历史测试回执与真实 git 提交（含真实 revert 与二次修复）；"
    "消息顺序与补丁围栏按真实相位拼装，判定行按组 check 从回执原文摘取（含参数变体，不改写），"
    "控制判别器证据预算内的会话体量",
    "补丁正文优先取真实提交 diff（去掉 ---/+++ 头以免被识别成独立补丁）；git 不可用时退化为"
    "提交号占位补丁并在 rows 里标记 patch_provenance=revision-marker",
    "official_score 恒为 null，全部数字为本地代理指标，不与任何公开榜单比较",
    "无模型参与：判别器、逐门复现与聚合都是确定性代码路径",
    "对照组个位数，只证明验证指标可判别，不估计真实分布",
)


def _commit_body(source: Path, sha: str) -> tuple[str, str, list[str], str]:
    """取真实提交的补丁正文、改动文件与主题；git 不可用时返回占位补丁。"""
    shown = subprocess.run(
        ["git", "-C", str(source), "show", "--format=%s", "--no-color", sha],
        capture_output=True,
        text=True,
        encoding="utf8",
        errors="replace",
    )
    if shown.returncode != 0:
        return f"# fix candidate {sha}\n", "revision-marker", [], ""
    lines = shown.stdout.splitlines()
    files = [m[2] for m in GIT_DIFF.finditer(shown.stdout)]
    body = "\n".join(
        line
        for line in lines
        if not line.startswith("--- ") and not line.startswith("+++ ")
    )
    return (
        body.replace("```", "'''").strip()[:MAX_BODY] + "\n",
        "commit-diff",
        files,
        lines[0] if lines else "",
    )


def _patch_path(check: str, files: list[str]) -> str:
    """优先取与 check 测试文件同干名的真实改动文件，否则派生 rank=2 的占位路径。"""
    test = check.split("::")[0]
    ordered = sorted(files, key=lambda name: ("test" in PurePosixPath(name).stem, name))
    for name in ordered:
        if match_rank(test, name) == 2:
            return name
    stem = PurePosixPath(test).stem
    return (stem[5:] if stem.startswith("test_") else stem + "_fix") + ".py"


def _messages(sha: str, contents: list[str], check: str, path: str, body: str) -> list[
    SourceMessage
]:
    """按真实相位拼装一次会话：修复前回执在补丁前，修复后回执在补丁后。

    批量采集的回执只有 revision 单相位（该真实提交上的判定），没有 task 尾消息时
    不构造空消息；双相位回执的拼装行为不变。
    """
    messages = [SourceMessage("user", f"failure in {check} at {sha[:10]}: fix the bug")]
    if contents and contents[0]:
        messages.append(SourceMessage("tool", contents[0]))
    messages.append(
        SourceMessage("assistant", f"```python path={path}\n{body}\n```")
    )
    tail = "\n".join(c for c in contents[1:] if c)
    if tail:
        messages.append(SourceMessage("tool", tail))
    return messages


def run_group(
    group: ContrastGroup, lab: Path, cache: Path | None = None
) -> dict[str, Any]:
    """把一个对照组的全部真实回执走 mem.add 写路径，测判别器触发与产出。"""
    cache_root = cache or (lab / "historical-tests")
    source_root = lab / "sources"
    shas = list(dict.fromkeys(m.sha for m in group.entries))
    query = f"fix the failure in {group.check}"
    records: list[dict[str, Any]] = []
    registry = get_registry()
    names = (selector.TRIGGERED, selector.NOTES, selector.ZERO_OUTPUT)
    with tempfile.TemporaryDirectory() as tmp:
        memory = CodingMemory(Path(tmp) / "db", policy=SearchPolicy())
        try:
            for sha in shas:
                contents = [
                    focus(str(item.get("content", "")), group.check)
                    for item in json.loads(
                        (cache_root / group.repo / f"{sha}.json").read_text("utf8")
                    )
                ]
                body, provenance, files, subject = _commit_body(
                    source_root / group.repo, sha
                )
                path = _patch_path(group.check, files)
                memory.add(sha, "u", sha, _messages(sha, contents, group.check, path, body))
                records.append(
                    {
                        "repo": group.repo,
                        "check": group.check,
                        "sha": sha,
                        "patch_path": path,
                        "patch_provenance": provenance,
                        "commit_subject": subject,
                    }
                )
            rows = memory.store.rows("u")
            seeds = {str(r["id"]): 0.1 for r in rows if r["role"] == "episode"}
            policy = SearchPolicy()
            info = trace_selector(memory.store, "u", query, dict(seeds), policy, None)
            before = {name: registry.counter(name).value for name in names}
            notes = selector.discriminate(
                memory.store, "u", query, dict(seeds), policy, None
            )
            deltas = {
                name: registry.counter(name).value - value
                for name, value in before.items()
            }
        finally:
            memory.close()
    return {
        "repo": group.repo,
        "task": shas[0],
        "noise": None,
        "arm": "contrast",
        "selector": info,
        "discriminator": {
            "query": query,
            "notes_count": len(notes),
            "notes": sorted(notes.values()),
            "counter_deltas": deltas,
        },
        "records": records,
    }


def build(
    lab: Path,
    groups: list[ContrastGroup] | None = None,
    cache: Path | None = None,
) -> dict[str, Any]:
    """构造并测量对照语料；没有可对比组时按规范抛 DMSAError。"""
    found, stats = (
        (groups, {}) if groups is not None else mine(cache or (lab / "historical-tests"))
    )
    if not found:
        raise DMSAError("no contrast corpus groups given")
    cases = [run_group(group, lab, cache) for group in found]
    measured = measure({"cases": cases})
    deltas = [case["discriminator"]["counter_deltas"] for case in cases]
    return {
        "official_score": None,
        "metric_type": "本地代理指标（official_score: null，非官方评测成绩）",
        "purpose": "为编码赛道补「同一 check 在两个补丁下判定相反」对照语料并测量判别器可用性",
        "requirement": (
            "判别器与四臂消融的唯一前提；验证指标 groups_contrast_available、"
            "notes>0 次数 / triggered 次数"
        ),
        "basis": (
            "算法在有相反对样本时能产出见 tests/test_diagnostic_selector.py::"
            "test_opposite_observations_have_priority_only_for_bug_queries；"
            "判定语义与 dmsa.memory.kernel.selector 共用 extraction.line_verdict"
        ),
        "mining": stats,
        "groups": [
            {
                "repo": group.repo,
                "check": group.check,
                "entry_index": group.entry_index,
                "states": sorted({m.state for m in group.entries}),
                "shas": sorted({m.sha for m in group.entries}),
                "evidence": [
                    {"sha": m.sha, "state": m.state, "line": m.line}
                    for m in group.entries
                ],
            }
            for group in found
        ],
        "cases": cases,
        "rows": [row for case in cases for row in case["records"]],
        "results": {
            "groups_contrast_available": measured["totals"]["groups_contrast_available"],
            "measurement": measured,
            "triggered": sum(int(d[selector.TRIGGERED]) for d in deltas),
            "notes_total": sum(int(d[selector.NOTES]) for d in deltas),
            "zero_output": sum(int(d[selector.ZERO_OUTPUT]) for d in deltas),
            "notes_gt_zero_cases": sum(
                1 for case in cases if case["discriminator"]["notes_count"] > 0
            ),
        },
        "caveats": list(CAVEATS),
    }


def main() -> None:
    """按命令行从回执缓存构造对照语料并写出结果文件。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lab", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--cache", type=Path, default=None)
    args = parser.parse_args()
    payload = build(args.lab.resolve(), cache=args.cache)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
    )
    LOG.info(
        "contrast corpus written",
        output=str(args.output),
        groups=len(payload["groups"]),
    )


if __name__ == "__main__":
    main()
