"""D 批盲审的输入完整性与独立判断记录，使用预先核对的解析和判分依赖。"""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from dataclasses import asdict
from pathlib import Path
from typing import Any

from benchmarks.memory_api.errors import MemoryApiCaseError
from benchmarks.memory_api.spec import CaseSpec, digest, load_cases

HERE = Path(__file__).resolve().parent
CASES = HERE.parent / "fresh" / "cases.jsonl"
SEAL = HERE / "inference.json"
FROZEN = "cc79ef154f87355555307e0ef420ea34eaf228452e6d86fa77bec8026c66da9b"
Rows = list[dict[str, Any]]


def sha(path: Path) -> str:
    """以文件原始字节为准。"""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check(ok: bool, where: str) -> None:
    """任一检查失败则停止签核。"""
    if not ok:
        raise MemoryApiCaseError(where)


def sources() -> dict[str, str]:
    """拒绝使用未经核对的判分器。"""
    modules = (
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
    base = Path("benchmarks") / "memory_api"
    actual = {name: sha(base / f"{name}.py") for name in modules}
    check(digest(actual) == FROZEN, "冻结裁判不一致")
    return actual


def distinct(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """拒绝重复 JSON 键覆盖。"""
    out = dict(pairs)
    check(len(pairs) == len(out), "重复 JSON 键")
    return out


def strict_input(path: Path, wanted: str) -> None:
    """比对路径摘要和输入条数。"""
    check(sha(path) == wanted, path.name)
    rows = path.read_text(encoding="utf-8").splitlines()
    check(len(rows) == 120, path.name)
    for row in rows:
        json.loads(row, object_pairs_hook=distinct)


def language(case: CaseSpec) -> str:
    """检查同一对中各条写入与检索的语言。"""
    texts = [
        text
        for side in (case.left, case.right)
        for text in (
            *(m["content"] for a in side.adds for m in a["messages"]),
            *(s["request"]["query"] for s in side.searches),
        )
    ]
    langs = {"zh" if re.search("[一-鿿]", text) else "en" for text in texts}
    check(len(langs) == 1, case.case_id)
    return langs.pop()


def inputs(expected: str) -> list[CaseSpec]:
    """检查逐族十对、语言对半、题面唯一及冻结输入。"""
    strict_input(CASES, expected)
    sources()
    cases = load_cases(CASES)
    counts = Counter((c.family, language(c)) for c in cases)
    check(len({c.family for c in cases}) == 12 and len(counts) == 24, "题族与语种")
    check(set(counts.values()) == {5}, "每族每种语言五对")
    seen = set()
    for c in cases:
        key = digest(
            sorted(
                digest(
                    [
                        [m["content"] for a in s.adds for m in a["messages"]],
                        [p["request"]["query"] for p in s.searches],
                    ]
                )
                for s in (c.left, c.right)
            )
        )
        check(key not in seen, f"{c.case_id} 重复题面")
        seen.add(key)
    return cases


def differences(a: Any, b: Any, path: str = "") -> list[str]:
    """列出左右题面不同的叶子字段，追加操作按一条请求计算。"""
    if type(a) is not type(b):
        return [path]
    if isinstance(a, dict):
        return [
            p for k in a.keys() | b.keys() for p in differences(a.get(k), b.get(k), f"{path}.{k}")
        ]
    if isinstance(a, (list, tuple)):
        out = [
            p
            for i, (x, y) in enumerate(zip(a, b, strict=False))
            for p in differences(x, y, f"{path}[{i}]")
        ]
        out.extend(f"{path}[{i}]" for i in range(min(len(a), len(b)), max(len(a), len(b))))
        return out
    return [] if a == b else [path]


def control(case: CaseSpec) -> str:
    """确保只差一条新增请求或同一位置的一个字段。"""
    diff = differences(asdict(case.left), asdict(case.right))
    check(len(diff) == 1, f"{case.case_id} {diff}")
    return diff[0]
