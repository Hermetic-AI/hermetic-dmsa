"""提分实验（选题二）的供给侧: 位置补读四组与人工位置参考组（goal 提示词 P0-E）.

地板问题现在最对症的问法是「给对位置能否改变结果」。本模块在同一总读取预算下给出
四种「把读取额度花在哪里」的方式, 只产出补读与旧修法文本, 不调模型、不接任何默认路径:

- ``query_terms``: 按问题词汇补读 —— 只用题面词汇在未展示的源码里找一段;
- ``history_pointer``: 取相似历史所指的位置 —— 证据里旧修法块的路径与 hunk 上下文符号;
- ``explanation_disagreement``: 按候选解释的分歧处补读 —— 两种来源指向不同位置时各读一处;
- ``old_fix_text``: 只给旧修法文本 —— 不读当前源码, 把额度花在旧修法差异上。

另设 ``human_reference`` 人工位置参考组: 位置来自人工标注, 只作上限诊断。候选位置由
:func:`benchmarks.coding.localization_metrics.candidates` 给出, 标注归人 —— 没有标注时
如实返回 ``unlabeled``, 不自己挑。

纪律: **旧版本的行号只作线索, 必须回到当前版本解析**（``SourceReader`` 按
(路径, 符号) 定位, 定位不到就记 ``missing``, 不按旧行号硬读）。所有臂的读取总量不超过
``BUDGET`` 个 token。历史链格式的证据委托 :func:`benchmarks.coding.chain_read.targeted`;
已展示行取自 :func:`benchmarks.coding.solver_surface.excerpts`。可编辑范围是否包含参考
修复只作诊断, 不排除其他等价解法。诊断口径与确定性自检见
:mod:`benchmarks.coding.localization_metrics`。
"""

from __future__ import annotations

import ast
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from benchmarks.coding.chain_read import targeted
from benchmarks.coding.pilot_arms import PilotError
from benchmarks.coding.pilot_supply import patch_target
from benchmarks.coding.public_replay import BUDGET
from benchmarks.coding.solver_surface import excerpts
from dmsa.memory import SourceReader

ARMS: tuple[str, ...] = (
    "query_terms",
    "history_pointer",
    "explanation_disagreement",
    "old_fix_text",
)
REFERENCE_ARM = "human_reference"
ALL_ARMS = (*ARMS, REFERENCE_ARM)
MAX_READS = 2
TERM_CANDIDATES = 3
_STOP = {"the", "and", "for", "with", "when", "from", "fix", "add", "support"}
_FIX_START = re.compile(r"```diff path=|^\+\+\+ b/", re.M)


@dataclass(frozen=True)
class LocalizationSupply:
    """一个位置补读臂的供给: 补读（最多两段）、旧修法文本、token 数与逐目标的去向审计."""

    arm: str
    reads: tuple[Any, ...]
    text: str
    tokens: int
    audit: dict[str, Any]


def checkout_view(root: Path, package: str, query: str) -> dict[str, set[int]]:
    """解题器基线面已展示的行（路径 → 一基行号）。"""
    return {
        path: set(map(int, re.findall(r"^(\d+)\|", text, re.M)))
        for path, text in excerpts(root, query, package).items()
    }


def evidence_targets(evidence: str) -> list[tuple[str, str]]:
    """相似历史所指的位置: 每个证据块一个 (路径, 符号), 去重保序; 解析不出的块跳过。"""
    blocks = re.split(r"(?=\[request=)", evidence) if "[request=" in evidence else [evidence]
    found: list[tuple[str, str]] = []
    for block in blocks:
        target = patch_target(block)
        if target and target not in found:
            found.append(target)
    return found


def term_candidates(
    files: Mapping[str, str],
    query: str,
    *,
    limit: int = TERM_CANDIDATES,
) -> list[tuple[str, str]]:
    """按问题词汇排出的候选位置 (路径, 顶层函数或类); 与题面无词交集的不入候选。"""
    terms = {t.lower() for t in re.findall(r"[a-zA-Z_]\w{2,}", query)} - _STOP
    scored: list[tuple[float, int, int, str, str]] = []
    for index, (path, code) in enumerate(sorted(files.items())):
        try:
            tree = ast.parse(code)
        except SyntaxError:
            continue
        lines = code.splitlines()
        for node in tree.body:
            if not isinstance(node, (ast.ClassDef, ast.FunctionDef)) or not node.end_lineno:
                continue
            name = node.name.lower()
            snippet = "\n".join(lines[node.lineno - 1 : node.end_lineno]).lower()
            score = sum(8 * (t == name) + 2 * (t in name) + min(snippet.count(t), 2) for t in terms)
            if score:
                scored.append((-score, index, node.lineno, path, node.name))
    return [(path, symbol) for _, _, _, path, symbol in sorted(scored)[:limit]]


def _label(target: tuple[str, str]) -> str:
    """审计用的目标标签。"""
    return f"{target[0]}::{target[1]}"


def _read_target(
    reader: SourceReader,
    query: str,
    shown: Mapping[str, set[int]],
    target: tuple[str, str],
    tokens: Any,
    budget: int,
) -> tuple[Any, str]:
    """把旧线索回到当前版本解析; 读不出或超出预算时返回去向, 不硬读。"""
    status = reader.target_status(target, shown)
    if status != "unseen":
        return None, status
    item = reader.read(
        query,
        f"[path={target[0]}][symbol={target[1]}]",
        shown,
        target=target,
        token_count=tokens,
        max_tokens=max(1, budget),
    )
    if item is None or tokens(item.text) > budget:
        return None, "outside_budget"
    return item, "delivered"


def _reads_for(
    reader: SourceReader,
    query: str,
    shown: Mapping[str, set[int]],
    targets: Sequence[tuple[str, str]],
    tokens: Any,
    budget: int,
) -> tuple[list[Any], dict[str, Any]]:
    """逐目标补读, 总量不超过预算; 每个目标的去向都记进审计。

    还有后续目标时, 首个目标只用一半额度（与 ``chain_read.targeted`` 同口径）,
    避免第一个目标把额度用光、后面的目标一律「预算外」。
    """
    reads: list[Any] = []
    audit: dict[str, Any] = {}
    grown = {path: set(lines) for path, lines in shown.items()}
    for index, target in enumerate(targets):
        if len(reads) == MAX_READS:
            audit[_label(target)] = "read_limit"
            continue
        used = tokens("\n".join(part.text for part in reads) + "\n") if reads else 0
        share = (budget - 4) // 2 if not reads and index + 1 < len(targets) else budget - used
        item, status = _read_target(reader, query, grown, target, tokens, share)
        audit[_label(target)] = status
        if item is not None:
            reads.append(item)
            grown.setdefault(item.path, set()).update(
                range(item.first, item.first + len(item.lines))
            )
    return reads, audit


def old_fix_text(evidence: str, tokenizer: Any) -> tuple[str, int]:
    """只给旧修法文本: 每个证据块从修法差异处起, 合计截到预算个 token。"""
    blocks = re.split(r"(?=\[request=)", evidence) if "[request=" in evidence else [evidence]
    parts = []
    for block in blocks:
        start = _FIX_START.search(block)
        if start:
            parts.append(block[start.start() :])
    text = "\n".join(parts)
    ids = tokenizer.encode(text).ids
    if len(ids) <= BUDGET:
        return text, len(ids)
    return tokenizer.decode(ids[:BUDGET]).rstrip("\ufffd"), BUDGET


def _disagreement_targets(
    files: Mapping[str, str], query: str, shown: Mapping[str, set[int]], evidence: str
) -> list[tuple[str, str]]:
    """候选解释的分歧处: 历史所指与词汇所指不同时两处都读, 一致时只读一处。"""
    history = evidence_targets(evidence)[:1]
    terms = term_candidates(files, query, limit=1)
    return [*history, *(terms if terms != history else [])]


def localize(
    arm: str,
    root: Path,
    package: str,
    query: str,
    evidence: str,
    tokenizer: Any,
    *,
    labels: Sequence[tuple[str, str]] = (),
) -> LocalizationSupply:
    """按臂给出补读供给（纯供给, 不调模型）; 预算统一为 ``BUDGET`` 个 token。"""
    from benchmarks.coding.public_solver import package_files

    if arm not in ALL_ARMS:
        raise PilotError(f"unknown localization arm: {arm}")

    def tokens(text: str) -> int:
        return len(tokenizer.encode(text).ids)

    if arm == "old_fix_text":
        text, size = old_fix_text(evidence, tokenizer)
        return LocalizationSupply(arm, (), text, size, {"fix_blocks": text.count("@@")})
    shown = checkout_view(root, package, query)
    if arm == "human_reference" and not labels:
        return LocalizationSupply(arm, (), "", 0, {"status": "unlabeled"})
    files = package_files(root, package)
    audit: dict[str, Any]
    reads: list[Any]
    if arm == "query_terms":
        item = SourceReader(files).read(query, "", shown, token_count=tokens, max_tokens=BUDGET)
        reads = [item] if item else []
        audit = {"query": "delivered" if item else "no_unseen_source"}
    elif evidence.startswith("[history-chain]"):
        found, audit = targeted(root, package, query, evidence, 2, tokenizer)
        reads = [item for item in found if item]
    else:
        reader = SourceReader(files)
        if arm == "history_pointer":
            targets = evidence_targets(evidence)
        elif arm == "human_reference":
            targets = list(labels)
        else:
            targets = _disagreement_targets(files, query, shown, evidence)
        reads, audit = _reads_for(reader, query, shown, targets, tokens, BUDGET)
        if arm == "human_reference":
            audit["status"] = "labeled"
    return _finish(arm, reads, audit, tokens)


def _finish(arm: str, reads: list[Any], audit: dict[str, Any], tokens: Any) -> LocalizationSupply:
    """收尾: 统计读取总 token 并打包。"""
    total = tokens("\n".join(part.text for part in reads)) if reads else 0
    return LocalizationSupply(arm, tuple(reads), "", total, audit)
