"""F 批独立盲核的只读输入校验。"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from dataclasses import asdict
from pathlib import Path
from typing import Any

from benchmarks.memory_api.errors import MemoryApiCaseError
from benchmarks.memory_api.spec import CaseSpec, SideSpec, digest, load_cases

AUDIT = Path(__file__).resolve().parent
BATCH = AUDIT.parent
PROJECT = AUDIT.parents[4]
CASES = BATCH / "fresh" / "cases.jsonl"
RUBRIC = BATCH.parent / "repair-1216e" / "rubric.md"
RUBRIC_HASH = "f27730e019b53ea0e69848e3d0bc1773b60f7073dd8db9e35f6ef61be19fa2a9"
ENGINE_HASH = "cc79ef154f87355555307e0ef420ea34eaf228452e6d86fa77bec8026c66da9b"
MODULES = (
    "spec",
    "spec_requests",
    "spec_gold",
    "gold_models",
    "judge",
    "markers",
    "relation",
    "verdicts",
    "errors",
)


def require(ok: bool, detail: str) -> None:
    """遇到不满足的条件立即停止，不写封存或签名。"""
    if not ok:
        raise MemoryApiCaseError(detail)


def sha(path: Path) -> str:
    """计算原始字节的摘要。"""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def engine_sources() -> dict[str, str]:
    """核对通用裁判和本轮标注规范。"""
    require(sha(RUBRIC) == RUBRIC_HASH, "F 批标注规范变更")
    folder = PROJECT / "benchmarks" / "memory_api"
    sources = {name: sha(folder / f"{name}.py") for name in MODULES}
    require(digest(sources) == ENGINE_HASH, "冻结裁判校验未通过")
    return sources


def unique_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """拒绝会在解析时静默覆盖的重复键。"""
    obj = dict(pairs)
    require(len(obj) == len(pairs), "输入包含重复的 JSON 键")
    return obj


def single_change(first: Any, second: Any, path: str = "") -> list[str]:
    """独立核对深层字段，仅将一条消息或一次单消息写入视为整体增量。"""
    if type(first) is type(second) and isinstance(first, dict):
        changes = [f"{path}/{key}" for key in first.keys() ^ second.keys()]
        for key in first.keys() & second.keys():
            changes.extend(single_change(first[key], second[key], f"{path}/{key}"))
        return changes
    if type(first) is type(second) and isinstance(first, (list, tuple)):
        if len(first) == len(second):
            return [
                change
                for i, (left, right) in enumerate(zip(first, second, strict=True))
                for change in single_change(left, right, f"{path}/{i}")
            ]
        require(path.endswith(("/adds", "/messages")), f"检索点列表变化 {path}")
        require(len(first) + 1 == len(second), f"非新增一条消息 {path}")
        for i in range(len(second)):
            if first == second[:i] + second[i + 1 :]:
                return [f"{path}/+{i}"]
        require(False, f"新增消息同时更动原有字段 {path}")
    return [] if type(first) is type(second) and first == second else [path]


def texts(side: SideSpec) -> tuple[str, ...]:
    """每一次写入应有唯一单行原件。"""
    require(all(len(op["messages"]) == 1 for op in side.adds), "一次写入有多条消息")
    items = tuple(op["messages"][0]["content"] for op in side.adds)
    for i, text in enumerate(items):
        require(text[0].isalpha() and len(text.splitlines()) == 1, "非单行文字开头原件")
        require(text == text.strip(), "原件有多余空白")
        for j, other in enumerate(items):
            if i != j:
                require(text.casefold() not in other.casefold(), "同侧原件重复或相互包含")
    return items


def checked_cases(expected: str) -> tuple[list[CaseSpec], dict[str, str]]:
    """只读取已指定摘要的题面，核对分布、原文和单变量。"""
    require(sha(CASES) == expected, "题面摘要不符")
    lines = CASES.read_text(encoding="utf-8").splitlines()
    require(len(lines) == 120, "行数异常")
    for line in lines:
        raw = json.loads(line, object_pairs_hook=unique_keys)
        require(
            set(raw)
            <= {"case_id", "family", "directions", "variable", "relation", "left", "right"},
            "题目额外字段",
        )
        for side in (raw["left"], raw["right"]):
            require(set(side) == {"adds", "searches"}, "一侧有额外字段")
            require(
                all(set(op) == {"probe_id", "request"} for op in side["searches"]), "检索额外字段"
            )
    cases = load_cases(CASES)
    distribution: Counter[tuple[str, str]] = Counter()
    changed: dict[str, str] = {}
    for case in cases:
        changes = single_change(asdict(case.left), asdict(case.right))
        require(len(changes) == 1, f"{case.case_id} 输入差异 {changes}")
        changed[case.case_id] = changes[0]
        for spec in (case.left, case.right):
            require(1 <= len(spec.searches) <= 2, "检索点数量超出规范")
            texts(spec)
        query = case.left.searches[0]["request"]["query"]
        lang = "zh" if any("\u4e00" <= c <= "\u9fff" for c in query) else "en"
        distribution[case.family, lang] += 1
    require(len({c.family for c in cases}) == 12, "题族数量异常")
    require(len(distribution) == 24 and set(distribution.values()) == {5}, "题族语言分配异常")
    return cases, changed
