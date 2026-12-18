"""盲审共用的文件完整性、题组结构和单变量核验。"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from pathlib import Path
from typing import Any

from benchmarks.memory_api.errors import MemoryApiCaseError
from benchmarks.memory_api.spec import CaseSpec, SideSpec, digest, load_cases

HERE = Path(__file__).resolve().parent
FRESH = HERE.parent / "fresh"
CASES = FRESH / "cases.jsonl"


def ensure(ok: bool, note: str) -> None:
    """出现任一不一致就阻止签发。"""
    if not ok:
        raise MemoryApiCaseError(note)


def sha(path: Path) -> str:
    """按原始字节取摘要。"""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def unique_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """拒绝重复字段，防止后值覆盖前值。"""
    row = dict(pairs)
    ensure(len(row) == len(pairs), "duplicate key")
    return row


def raw_rows(path: Path) -> list[dict[str, Any]]:
    """只接受无空行、无重复字段的对象列表。"""
    rows = [
        json.loads(line, object_pairs_hook=unique_keys)
        for line in path.read_text(encoding="utf-8").splitlines()
    ]
    ensure(len(rows) == 120 and all(isinstance(r, dict) for r in rows), "row count")
    return rows


def emit(path: Path, payload: object) -> None:
    """只写一次，避免事后覆盖已封存判断。"""
    with path.open("x", encoding="utf-8", newline="\n") as out:
        json.dump(payload, out, sort_keys=True, ensure_ascii=False, indent=2)
        out.write("\n")


def texts(side: SideSpec) -> list[str]:
    """按写入顺序列出原始证据。"""
    return [msg["content"] for add in side.adds for msg in add["messages"]]


def checked() -> list[CaseSpec]:
    """逐字段核对题库，并拒绝左右对换后的重复题。"""
    cases = load_cases(CASES)
    counts = Counter(c.family for c in cases)
    ensure(len(counts) == 12 and set(counts.values()) == {10}, "unbalanced families")
    seen = set()
    for raw, case in zip(raw_rows(CASES), cases, strict=True):
        ensure(
            set(raw)
            <= {"case_id", "family", "relation", "variable", "directions", "left", "right"},
            case.case_id,
        )
        sides: list[str] = []
        for label in ("left", "right"):
            side = raw[label]
            ensure(set(side) == {"adds", "searches"}, case.case_id)
            for item in side["searches"]:
                ensure(set(item) == {"request", "probe_id"}, case.case_id)
            sides.append(digest([side["adds"], [s["request"] for s in side["searches"]]]))
        signature = tuple(sorted(sides))
        ensure(signature not in seen, case.case_id)
        seen.add(signature)
    return cases


def differences(a: Any, b: Any, field: str = "") -> list[str]:
    """枚举不同叶子，完整插入或删除一条记录算一处。"""
    if a == b and type(a) is type(b):
        return []
    if isinstance(a, dict) and isinstance(b, dict):
        result: list[str] = []
        for key in sorted(a.keys() | b.keys()):
            path = f"{field}.{key}"
            if key in a and key in b:
                result.extend(differences(a[key], b[key], path))
            else:
                result.append(path)
        return result
    if isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            longer, shorter = (a, b) if len(a) > len(b) else (b, a)
            for pos in range(len(longer)):
                if longer[:pos] + longer[pos + 1 :] == shorter:
                    return [f"{field}[{pos}]"]
            return [field + ".multiple", field + ".changes"]
        return [
            path
            for i, (x, y) in enumerate(zip(a, b, strict=True))
            for path in differences(x, y, f"{field}[{i}]")
        ]
    return [field]
