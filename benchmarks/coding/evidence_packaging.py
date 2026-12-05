"""证据装包的两种可选处理：补窗（augment）与剔除（prune）。

展示源码窗口由 :func:`benchmarks.coding.public_solver.excerpts` 按 query 打分取 AST 节点得到，
并不跟随证据；模型照证据改到窗口外的行时必然被拒（`range outside shown lines`）。本模块提供两种
最小改动的装包方式，由 `public_solver.solve(evidence_mode=...)` 选择，默认 `keep` 保持原行为：

- `augment`：把证据 hunk 覆盖的当前行补进展示窗口，使这些行变成可编辑；
- `prune`：整块丢掉没有任何 hunk 落在展示窗口内的 diff 块，其余文本原样保留。
"""

from __future__ import annotations

import re

from benchmarks.coding.prompt_recovery import hunk_span, parse_hunks


def evidence_hunk_lines(evidence: str) -> dict[str, set[int]]:
    """证据里的 diff hunk 在旧文件里覆盖的行号，按路径汇总。"""
    out: dict[str, set[int]] = {}
    for hunk in parse_hunks(evidence):
        out.setdefault(hunk["path"], set()).update(hunk_span(hunk))
    return out


def augment_sources(
    sources: dict[str, str], evidence: str, files: dict[str, str]
) -> dict[str, str]:
    """补窗：把证据 hunk 指向的行区间补进展示源码，不改变已有窗口，也不引入新的检索。"""
    for path, numbers in evidence_hunk_lines(evidence).items():
        body = files.get(path)
        if body is None:
            continue
        lines = body.splitlines()
        block = "\n".join(f"{n}|{lines[n - 1]}" for n in sorted(numbers) if 1 <= n <= len(lines))
        if block and block not in sources.get(path, ""):
            sources[path] = sources.get(path, "") + "\n" + block + "\n"
    return sources


def prune_evidence(evidence: str, sources: dict[str, str]) -> str:
    r"""剔除：整块丢掉没有任何 hunk 落在展示窗口内的 diff 块，其余文本原样保留。

    没有丢弃任何块时必须逐字返回原证据：早期实现无条件走 ``"\n".join(splitlines())``，会把末尾
    换行吃掉，导致「什么都没剔」的臂与基线只差一个字符，却足以改变模型回答（见
    ``benchmarks/results/prompt-perturbation-1206.json``）。
    """
    shown = {
        path: {int(n) for n in re.findall(r"^(\d+)\|", text, re.M)}
        for path, text in sources.items()
    }
    out: list[str] = []
    block: list[str] = []
    dropped = False

    def flush() -> None:
        nonlocal dropped
        if not block:
            return
        text = "\n".join(block)
        if any(
            hunk["path"] in shown and hunk_span(hunk) & shown[hunk["path"]]
            for hunk in parse_hunks(text)
        ):
            out.extend(block)
        else:
            dropped = True

    for line in evidence.splitlines():
        if line.strip().startswith("```diff"):
            flush()
            block = [line]
        elif block:
            block.append(line)
            if line.strip() == "```":
                flush()
                block = []
        else:
            out.append(line)
    flush()
    if not dropped:
        return evidence
    text = "\n".join(out)
    if evidence.endswith("\n") and not text.endswith("\n"):
        text += "\n"
    return text


def apply_mode(
    mode: str, sources: dict[str, str], evidence: str, files: dict[str, str]
) -> tuple[dict[str, str], str]:
    """按模式返回（展示源码, 证据）；`keep` 原样返回。"""
    if mode == "augment":
        return augment_sources(sources, evidence, files), evidence
    if mode == "prune":
        return sources, prune_evidence(evidence, sources)
    return sources, evidence
