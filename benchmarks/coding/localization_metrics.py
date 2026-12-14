"""位置补读实验（goal 提示词 P0-E）的诊断口径与确定性自检.

四组供给在 :mod:`benchmarks.coding.localization_arms`; 这里放规格点名要记录的几个量:
首次命中有效位置的耗时、可编辑范围包含参考修复的比例、无关编辑量, 以及供人工标注的
位置候选。全部只做计算与核对, 不调模型、不标注 —— **候选由程序出, 标注归人**。
"""

from __future__ import annotations

import tempfile
from collections.abc import Mapping, Sequence
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from benchmarks.coding.localization_arms import (
    ALL_ARMS,
    REFERENCE_ARM,
    LocalizationSupply,
    evidence_targets,
    localize,
    term_candidates,
)
from benchmarks.coding.public_replay import BUDGET


def coverage(
    reads: Sequence[Any], shown: Mapping[str, set[int]], reference: Mapping[str, set[int]]
) -> dict[str, Any]:
    """可编辑范围（已展示行 + 补读行）覆盖参考修复的比例; 只作诊断, 不排除等价解法。"""
    editable = {path: set(lines) for path, lines in shown.items()}
    for item in reads:
        editable.setdefault(item.path, set()).update(
            range(item.first, item.first + len(item.lines))
        )
    total = sum(len(lines) for lines in reference.values())
    covered = sum(len(lines & editable.get(path, set())) for path, lines in reference.items())
    return {
        "reference_lines": total,
        "covered_lines": covered,
        "coverage_ratio": round(covered / total, 4) if total else None,
        "reference_expressible": bool(total) and covered == total,
    }


def unrelated_edits(
    edits: Sequence[Mapping[str, Any]], reference: Mapping[str, set[int]]
) -> dict[str, Any]:
    """无关编辑量: 落在参考修复行之外的编辑行数与占比（每条编辑给 path/first/last）。"""
    related = unrelated = 0
    for edit in edits:
        inside = reference.get(str(edit.get("path", "")), set())
        for line in range(int(edit["first"]), int(edit["last"]) + 1):
            if line in inside:
                related += 1
            else:
                unrelated += 1
    total = related + unrelated
    return {
        "related_lines": related,
        "unrelated_lines": unrelated,
        "unrelated_ratio": round(unrelated / total, 4) if total else None,
    }


def first_hit_ms(reads: Sequence[Mapping[str, Any]], reference: Mapping[str, set[int]]) -> Any:
    """首次命中有效位置的耗时: 第一个与参考修复相交的补读的累计毫秒数; 没有则为 None。"""
    for item in reads:
        first, last = int(item["first"]), int(item["last"])
        if set(range(first, last + 1)) & reference.get(str(item["path"]), set()):
            return item["ms"]
    return None


def candidates(files: Mapping[str, str], query: str, evidence: str) -> list[dict[str, str]]:
    """供人工标注的位置候选（相似历史所指 + 问题词汇所指, 去重）; 标注归人。"""
    found = [
        {"path": path, "symbol": symbol, "source": "history"}
        for path, symbol in evidence_targets(evidence)
    ]
    known = {(row["path"], row["symbol"]) for row in found}
    for path, symbol in term_candidates(files, query):
        if (path, symbol) not in known:
            found.append({"path": path, "symbol": symbol, "source": "query_terms"})
    return found


class CharTokenizer:
    """四个字符记一个 token 的假分词器, 只为自检与测试的可重复性服务。"""

    def encode(self, text: str) -> Any:
        """返回长度为字符数除以四的 id 列表。"""
        return SimpleNamespace(ids=list(range(len(text) // 4)))

    def decode(self, ids: Sequence[int]) -> str:
        """假分词器不还原文本; 自检只校验预算与可重复。"""
        return ""


# 超过解题器摘录上限（4500 字符）的函数体: 基线面不会展示它, 补读才有对象。
_LONG_BODY = "    x = 1\n" * 900
_HEAD = "[request=abc session=abc message=m1 chars=0:9 role=assistant]\n"
LOAD = "demo/core.py", "load"
GUARD = "demo/util.py", "isolation_guard"


def _fixture(base: Path) -> tuple[str, str, str]:
    """在 base 下写一份合成小包, 返回 (题面, 指向 load 的旧修法证据, 指向 isolation_guard 的)。"""
    package = base / "demo"
    package.mkdir(parents=True)
    (package / "core.py").write_text(
        f"def load(key):\n{_LONG_BODY}    return key\n\n\n"
        "def save(key, value):\n    return value\n",
        encoding="utf8",
    )
    (package / "util.py").write_text(
        f"def tenant_split(key):\n    return key.split('/')\n\n\n"
        f"def isolation_guard(key):\n{_LONG_BODY}    return key\n",
        encoding="utf8",
    )
    fix = (
        _HEAD + "+++ b/demo/core.py\n@@ -900,3 +900,3 @@ def load(key):\n-    return key\n+    x\n"
    )
    guard = (
        _HEAD + "+++ b/demo/util.py\n@@ -900,3 +900,3 @@ def isolation_guard(key):\n"
        "-    return key\n+    x\n"
    )
    return "load should split tenant keys", fix, guard


def selfcheck() -> dict[str, Any]:
    """确定性自检: 在临时目录的合成小包上跑全部臂, 校验预算、解析、分歧与可重复。"""
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        query, fix, guard = _fixture(base)
        tok = CharTokenizer()

        def run(arm: str, evidence: str = fix, **extra: Any) -> LocalizationSupply:
            return localize(arm, base, "demo", query, evidence, tok, **extra)

        report: dict[str, Any] = {}
        for arm in ALL_ARMS:
            first = run(arm, labels=[GUARD])
            report[arm] = {
                "reads": len(first.reads),
                "tokens": first.tokens,
                "within_budget": first.tokens <= BUDGET,
                "deterministic": first == run(arm, labels=[GUARD]),
            }
        resolved = [(item.path, item.symbol) for item in run("history_pointer").reads]
        report["history_pointer_resolved"] = [f"{path}:{symbol}" for path, symbol in resolved]
        report["disagreement_reads_two"] = len(run("explanation_disagreement", guard).reads)
        report["human_reference_unlabeled_without_labels"] = (
            run(REFERENCE_ARM).audit.get("status") == "unlabeled"
        )
        report["human_reference_read_labeled"] = len(run(REFERENCE_ARM, labels=[GUARD]).reads)
        rows = [row for row in report.values() if isinstance(row, dict)]
        report["ok"] = (
            all(row["within_budget"] and row["deterministic"] for row in rows)
            and resolved == [LOAD]
            and report["disagreement_reads_two"] == 2
            and report["human_reference_unlabeled_without_labels"]
            and report["human_reference_read_labeled"] == 1
        )
        return report
