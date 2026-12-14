"""对照语料挖掘：从回执缓存筛「同一 check 在同相位、多补丁判定相反」的证据组。

被 ``contrast_corpus`` 调用：按 ``(repo, check, entry_index)`` 归组回执判定行（判定口径
与 ``dmsa.memory.kernel.selector`` 共用 ``extraction.line_verdict``），要求同组内
≥2 个真实提交且 ≥2 种判定；另统计同提交内翻转（不同相位，不计入对照组）。``focus``
按 check 摘取回执判定行原文，供测量会话控制判别器证据预算内的体量。
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from dmsa.memory.coding.extraction import line_verdict
from dmsa.memory.kernel import selector


@dataclass(frozen=True)
class Observation:
    """一条真实回执观察：某提交某相位上对某 check 的判定。"""

    sha: str
    entry_index: int
    phase: str
    state: str
    line: str


@dataclass
class ContrastGroup:
    """同一 check 在同一相位、多个真实补丁下判定相反的证据组。"""

    repo: str
    check: str
    entry_index: int
    entries: list[Observation]


def focus(content: str, check: str) -> str:
    """按 check 摘取回执判定行原文（含参数变体），控制会话证据体量。"""
    lines = [
        line
        for line in content.splitlines()
        if any(
            m == check or m.startswith(check + "[")
            for m in selector.CHECK.findall(line)
        )
    ]
    return "\n".join(lines)


def mine(cache: Path) -> tuple[list[ContrastGroup], dict[str, Any]]:
    """扫描回执缓存，筛同相位跨提交判定相反的组，并统计同提交内翻转数。"""
    observations: dict[tuple[str, str], list[Observation]] = {}
    intra: dict[tuple[str, str, str], set[str]] = {}
    stats: dict[str, Any] = {
        "files": 0,
        "entries": 0,
        "verdict_lines": 0,
        "checks": 0,
        "intra_revision_flip_checks": 0,
    }
    for path in sorted(cache.glob("*/*.json")):
        repo = path.parent.name
        sha = path.stem
        stats["files"] += 1
        for index, item in enumerate(json.loads(path.read_text("utf8"))):
            stats["entries"] += 1
            phase = str(item.get("phase"))
            for line in str(item.get("content", "")).splitlines():
                checks = selector.CHECK.findall(line)
                state = line_verdict(line)
                if len(checks) != 1 or not state:
                    continue
                stats["verdict_lines"] += 1
                record = Observation(sha, index, phase, state, line.strip())
                observations.setdefault((repo, checks[0]), []).append(record)
                intra.setdefault((repo, sha, checks[0]), set()).add(state)
    stats["checks"] = len(observations)
    stats["intra_revision_flip_checks"] = sum(
        1 for states in intra.values() if len(states) > 1
    )
    groups = []
    for (repo, check), records in observations.items():
        by_index: dict[int, list[Observation]] = {}
        for record in records:
            by_index.setdefault(record.entry_index, []).append(record)
        for index, members in by_index.items():
            if len({m.sha for m in members}) > 1 and len({m.state for m in members}) > 1:
                groups.append(ContrastGroup(repo, check, index, members))
    return groups, stats
