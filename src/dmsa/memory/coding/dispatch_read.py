"""从 Search 的双实现回执中补读旧测试实际到达、当前窗口还缺失的文件。"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping, Set

from dmsa.memory.coding.source_read import SourceRead, SourceReader

_HEADER = re.compile(
    r"^historical_dispatch=([\w./-]+\.py):([1-9][0-9]{0,7}) @([a-f0-9]{64}) "
    r"rev=([a-f0-9]{40}|[a-f0-9]{64})$",
    re.M,
)
_ROW = re.compile(
    r"^observed_target=([\w./-]+\.py)::([\w.]+) line=([1-9][0-9]{0,7}) \[([\w.:-]+)\] (.+)$"
)
_HOP = re.compile(
    r"^observed_helper=([\w./-]+\.py)::([\w.]+) line=([1-9][0-9]{0,7}) "
    r"via=([\w.]+):([1-9][0-9]{0,7}) \[([\w.:-]+)\] (.+)$",
    re.M,
)


def dispatch_point(
    evidence: str,
    revision: str,
    files: Mapping[str, str],
    shown: Mapping[str, Set[int]],
    prefer_helper: bool,
) -> tuple[str, str, int, str, int] | None:
    """从投递的历史头部解析未展示的位置与直接调用它的父方法。"""
    if not evidence.startswith("[history-chain]\n"):
        return None
    prefix = evidence.partition("[request=")[0]
    heads = list(_HEADER.finditer(prefix))
    if len(heads) != 1 or heads[0][4] != revision:
        return None
    head = heads[0]
    records = prefix[head.end() :].splitlines()[1:3]
    if len(records) != 2 or len(re.findall("^observed_target=", prefix, re.M)) != 2:
        return None
    targets = []
    for record in records:
        match = _ROW.fullmatch(record)
        if not match:
            return None
        path, symbol, number, parameter, quote = match.groups()
        lines = files.get(path, "").splitlines()
        line = int(number)
        if not 1 <= line <= len(lines) or lines[line - 1].strip() != quote:
            return None
        targets.append((path, symbol, line, parameter))
    missing = [target for target in targets if not shown.get(target[0])]
    if len(missing) != 1 or targets[0][1].rsplit(".", 1)[-1] != targets[1][1].rsplit(".", 1)[-1]:
        return None
    path, symbol, line, parameter = missing[0]
    if head[1] not in files or not 1 <= int(head[2]) <= len(files[head[1]].splitlines()):
        return None
    caller, call_line = symbol, line
    if prefer_helper:
        hops = [
            h
            for h in _HOP.finditer(prefix)
            if h[1] == path and h[4] == symbol and h[6] == parameter
        ]
        if len(hops) != 1:
            return None
        hop = hops[0]
        caller, call_line = hop[4], int(hop[5])
        symbol, line = hop[2], int(hop[3])
        rows = files[path].splitlines()
        if not (
            1 <= line <= len(rows)
            and rows[line - 1].strip() == hop[7]
            and 1 <= int(hop[5]) <= len(rows)
            and symbol != hop[4]
            and symbol.rpartition(".")[0] == hop[4].rpartition(".")[0]
        ):
            return None
    return path, symbol, line, caller, call_line


def read_dispatch(
    evidence: str,
    revision: str,
    files: Mapping[str, str],
    shown: Mapping[str, Set[int]],
    query: str,
    *,
    token_count: Callable[[str], int],
    max_tokens: int = 256,
    prefer_helper: bool = False,
) -> SourceRead | None:
    """按同一快照核对两个已执行位置，只有恰好缺一个文件才分配补读额度。"""
    point = dispatch_point(evidence, revision, files, shown, prefer_helper)
    if point is None:
        return None
    path, symbol, line, _, _ = point
    return SourceReader(files).read(
        query,
        "",
        shown,
        target=(path, symbol),
        executed_lines={path: {line}},
        token_count=token_count,
        max_tokens=max_tokens,
    )
