"""缺陷根因因果链: 测试失败 → 栈帧 → 修改点 → 引入版本, 只从原文确定性抽取.

链条各段只在原文有明确证据时成立: 失败节点来自 pytest 判定行, 堆栈帧来自同一段
失败输出的回溯（最深帧是失败现场）, 修改点复用 history-chain 的 entry, 引入版本
来自「first bad commit / regressed since」这类显式表述。缺证据的段显式记 ``missing``,
不跨段猜链接, 也不生成新的修复方案。
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence

from dmsa.memory.coding.extraction import line_verdict
from dmsa.memory.kernel.selector import CHECK

FRAME = re.compile(r'File "(?P<path>[\w./-]+\.py)", line \d+, in (?P<name>[\w<>]+)')
INTRODUCED = re.compile(
    r"(?:first bad commit|introduced (?:in|by)|regressed (?:in|since)"
    r"|引入(?:版本|于)|回溯到)[^\n]{0,60}",
    re.I,
)
VERSIONISH = re.compile(r"\b(?:v?\d+\.\d+(?:\.\d+){0,2}|[0-9a-f]{7,40})\b")

Candidate = tuple[str, float, Mapping[str, object]]


def _failure(text: str) -> tuple[str, str]:
    """在文本里找唯一失败节点与随附回溯的最深帧; 没有失败节点返回空节点."""
    node = ""
    for line in text.splitlines():
        names = CHECK.findall(line)
        if not node and len(names) == 1 and line_verdict(line) == "FAILED":
            node = f"{names[0]} FAILED"
    frames = ""
    matches = list(FRAME.finditer(text))
    if node and matches:
        deepest = matches[-1]
        frames = f"{deepest['path']}::{deepest['name']}"
    return node, frames


def _introduced(text: str) -> str:
    """找显式引入版本表述中的版本号或提交哈希; 没有返回空."""
    match = INTRODUCED.search(text)
    if not match:
        return ""
    token = VERSIONISH.search(match.group(0))
    return token.group(0) if token else ""


def _change(chain_note: str) -> str:
    """从 history-chain 笔记取修改点 entry; 没有返回 missing."""
    for line in chain_note.splitlines():
        if line.startswith("entry="):
            return line[len("entry=") :]
    return "missing"


def root_cause_note(ranked: Sequence[Candidate], chain_note: str = "") -> str:
    """把失败检查、堆栈帧、修改点与引入版本拼成根因链笔记; 无失败证据时不产出.

    链条以失败节点为锚: 没有失败节点就没有根因链可言, 返回空串。有失败节点时
    各段缺证据显式记 ``missing``, 修改点只从 history-chain 的 entry 复制, 不自造。
    """
    failure = ""
    frames = ""
    introduced = ""
    for cid, _, row in ranked[:32]:
        if row["role"] not in ("tool", "user"):
            continue
        text = str(row["text"])
        if not failure:
            node, frame = _failure(text)
            if node:
                failure = f"{node} @{cid}"
                frames = f"{frame} @{cid}" if frame else ""
        if not introduced:
            token = _introduced(text)
            if token:
                introduced = f"{token} @{cid}"
    if not failure:
        return ""
    return (
        "[root-cause]\n"
        f"failure={failure}\n"
        f"frames={frames or 'missing'}\n"
        f"change={_change(chain_note)}\n"
        f"introduced={introduced or 'missing'}\n"
    )
