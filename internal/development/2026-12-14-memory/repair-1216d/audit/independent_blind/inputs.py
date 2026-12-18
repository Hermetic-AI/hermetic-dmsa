"""D 轮盲核输入校验与冻结来源摘要。"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from pathlib import Path
from typing import Any

from benchmarks.memory_api.errors import MemoryApiCaseError
from benchmarks.memory_api.spec import CaseSpec, digest, load_cases

PROJECT = Path(__file__).resolve().parents[6]
DROOT = Path(__file__).resolve().parents[2]
FRESH = DROOT / "fresh"
CASES = FRESH / "cases.jsonl"
GOLD = FRESH / "gold.jsonl"
AUTHOR = FRESH / "author.json"
OUTPUT = Path(__file__).resolve().parent
EXPECTED_CASES = "48a3f78adb2d948a98f26d3aa7f6ef0d83c942a88a6dd6d44ca09f43643345a6"
EXPECTED_GOLD = "47841983972f4ab838fab612f45f93a772b321e0be37c0af70f901f81d0b42cd"
EXPECTED_AUTHOR = "087c7e7f58e4148e5031f2d9f013797a0ccad673a3fd45c139899c719ae1c0c6"
EXPECTED_ENGINE = "cc79ef154f87355555307e0ef420ea34eaf228452e6d86fa77bec8026c66da9b"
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


def sha(path: Path) -> str:
    """以原始字节计算 SHA-256。"""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def require(condition: bool, detail: str) -> None:
    """拒绝不满足的冻结前置条件。"""
    if not condition:
        raise MemoryApiCaseError(detail)


def frozen_sources() -> dict[str, str]:
    """校验并返回通用独立裁判的逐文件摘要。"""
    base = PROJECT / "benchmarks" / "memory_api"
    checksums = {name: sha(base / f"{name}.py") for name in MODULES}
    require(digest(checksums) == EXPECTED_ENGINE, "通用裁判摘要与冻结版本不符")
    return checksums


def unique_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """拒绝 JSON 中重复键被覆盖。"""
    mapping = dict(pairs)
    require(len(mapping) == len(pairs), "JSON 存在重复键")
    return mapping


def read_cases() -> list[CaseSpec]:
    """只读校验冻结题面，不打开金标。"""
    require(sha(CASES) == EXPECTED_CASES, "题面摘要不符")
    raw = CASES.read_text(encoding="utf-8").splitlines()
    require(len(raw) == 120, "题面条数不符")
    for line in raw:
        json.loads(line, object_pairs_hook=unique_pairs)
    cases = load_cases(CASES)
    families = Counter(case.family for case in cases)
    require(len(families) == 12 and set(families.values()) == {10}, "题族分布不符")
    for family in families:
        zh = sum(
            any("\u4e00" <= char <= "\u9fff" for char in case.left.searches[0]["request"]["query"])
            for case in cases
            if case.family == family
        )
        require(zh == 5, f"{family} 语种平衡不符")
    return cases
